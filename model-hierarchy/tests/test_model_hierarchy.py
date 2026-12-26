"""Tests for the model-hierarchy proposal. Standard library only.

Run from the repository root:
    python3 -m unittest discover -s model-hierarchy/tests -v

Optional environment:
    PYA_V1_SCHEMA_DIR  directory holding the frozen research contracts/v1/schemas
                       (catalog-item.schema.json, common.schema.json); enables
                       v1 schema conformance of every projected item.
    PYA_PG_BIN         directory with initdb/pg_ctl/psql; runs the DDL and
                       fixtures against a throwaway PostgreSQL cluster.
"""

import copy
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import model_hierarchy as mh  # noqa: E402

SQL_PATH = HERE / "sql" / "001_model_hierarchy.sql"
FIXTURES = HERE / "fixtures"


def fixture(name):
    return mh.load(FIXTURES / name)


def v1_item(name):
    with open(FIXTURES / "v1" / name, encoding="utf-8") as handle:
        return json.load(handle)


def sql_statements(dialect):
    text = SQL_PATH.read_text(encoding="utf-8")
    text = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("--"))
    statements = [s.strip() for s in text.split(";\n") if s.strip()]
    if dialect == "sqlite":
        statements = [s for s in statements if not s.upper().startswith(("CREATE SCHEMA", "SET "))]
    return statements


def sqlite_db(doc=None):
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys = ON")
    for statement in sql_statements("sqlite"):
        conn.execute(statement)
    if doc is not None:
        insert_doc(conn, doc)
    return conn


def insert_doc(conn, doc):
    for table in mh.TABLE_ORDER:
        rows = mh.table_rows(doc, table)
        # parents before children for self references
        if table == "model_release":
            rows.sort(key=lambda r: r["derived_from_release_id"] is not None)
        if table == "model_artifact":
            rows.sort(key=lambda r: r["parent_artifact_id"] is not None)
        for row in rows:
            cols = ", ".join(row)
            marks = ", ".join("?" for _ in row)
            conn.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})", list(row.values()))


# ---------------------------------------------------------------- mini JSON Schema
class MiniSchema:
    """Just enough draft 2020-12 to check projected items against frozen v1."""

    def __init__(self, schema_dir):
        self.docs = {}
        for name in ("catalog-item.schema.json", "common.schema.json"):
            with open(Path(schema_dir) / name, encoding="utf-8") as handle:
                self.docs[name] = json.load(handle)

    def errors(self, value, schema=None, doc="catalog-item.schema.json", path="$"):
        if schema is None:
            schema = self.docs[doc]
        out = []
        if "$ref" in schema:
            target, _, pointer = schema["$ref"].partition("#")
            ref_doc = target or doc
            node = self.docs[ref_doc]
            for part in pointer.strip("/").split("/"):
                if part:
                    node = node[part]
            out += self.errors(value, node, ref_doc, path)
        kinds = {"object": dict, "array": list, "string": str, "boolean": bool}
        expected = schema.get("type")
        if expected:
            ok = (isinstance(value, (int, float)) and not isinstance(value, bool)) if expected == "number" else (
                isinstance(value, int) and not isinstance(value, bool)) if expected == "integer" else isinstance(
                value, kinds[expected])
            if not ok:
                return out + [f"{path}: expected {expected}"]
        if "const" in schema and value != schema["const"]:
            out.append(f"{path}: expected const {schema['const']!r}")
        if "enum" in schema and value not in schema["enum"]:
            out.append(f"{path}: {value!r} not in enum")
        if isinstance(value, str):
            if "pattern" in schema and not re.search(schema["pattern"], value):
                out.append(f"{path}: pattern mismatch")
            if len(value) < schema.get("minLength", 0) or len(value) > schema.get("maxLength", 1 << 30):
                out.append(f"{path}: length out of range")
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value < schema.get("minimum", value):
            out.append(f"{path}: below minimum")
        if isinstance(value, list):
            if len(value) < schema.get("minItems", 0):
                out.append(f"{path}: too few items")
            if schema.get("uniqueItems") and len({json.dumps(v, sort_keys=True) for v in value}) != len(value):
                out.append(f"{path}: items not unique")
            if "items" in schema:
                for i, v in enumerate(value):
                    out += self.errors(v, schema["items"], doc, f"{path}[{i}]")
        if isinstance(value, dict):
            for key in schema.get("required", []):
                if key not in value:
                    out.append(f"{path}: missing {key}")
            props = schema.get("properties", {})
            patterns = schema.get("patternProperties", {})
            for key, v in value.items():
                if key in props:
                    out += self.errors(v, props[key], doc, f"{path}.{key}")
                    continue
                matched = [p for p in patterns if re.search(p, key)]
                for p in matched:
                    out += self.errors(v, patterns[p], doc, f"{path}.{key}")
                if not matched and schema.get("additionalProperties") is False:
                    out.append(f"{path}: unexpected property {key}")
        for sub in schema.get("allOf", []):
            if "if" in sub:
                if not self.errors(value, sub["if"], doc, path):
                    out += self.errors(value, sub.get("then", {}), doc, path)
            else:
                out += self.errors(value, sub, doc, path)
        return out


# ---------------------------------------------------------------- tests
class FixtureValidation(unittest.TestCase):
    def test_fixtures_are_valid(self):
        for name in ("synthetic.json", "public-evidence.json"):
            with self.subTest(name=name):
                self.assertEqual(mh.validate(fixture(name)), [])

    def test_synthetic_exercises_family_release_artifact_chain(self):
        doc = fixture("synthetic.json")
        tuned = next(r for r in doc["model_release"] if r["release_id"] == "rel.fixture-aurora-7b-v1-tuned")
        self.assertEqual(tuned["family_id"], "fam.fixture-aurora")
        lora = next(a for a in doc["model_artifact"] if a["derivation"] == "adapter")
        self.assertEqual(lora["parent_artifact_id"], "art.fixture-aurora-7b-v1.bf16")

    def test_public_identity_states_follow_hash_coverage(self):
        doc = fixture("public-evidence.json")
        states = {a["artifact_id"]: mh.artifact_identity_state(doc, a["artifact_id"]) for a in doc["model_artifact"]}
        self.assertEqual(states, {
            "art.qwen.qwen3-8b.b968826.safetensors": "pinned_revision",  # 1 of 15 files hashed
            "art.huggingfacetb.smollm2-135m-instruct.12fd25f.safetensors": "pinned_files",
            "art.bartowski.smollm2-135m-instruct-gguf.09816ac.f16": "pinned_files",
        })

    def test_public_family_is_unresolved_not_invented(self):
        doc = fixture("public-evidence.json")
        self.assertEqual(doc["model_family"], [])
        self.assertTrue(all(r.get("family_id") is None for r in doc["model_release"]))


class NegativeValidation(unittest.TestCase):
    def mutate(self, fn):
        doc = copy.deepcopy(fixture("synthetic.json"))
        fn(doc)
        return mh.validate(doc)

    def assertProblem(self, problems, fragment):
        self.assertTrue(any(fragment in p for p in problems), problems)

    def test_bad_sha256(self):
        problems = self.mutate(lambda d: d["model_artifact_file"][0].update(sha256="ABC"))
        self.assertProblem(problems, "64 lowercase hex")

    def test_hash_without_source(self):
        problems = self.mutate(lambda d: d["model_artifact_file"][0].update(hash_source=None))
        self.assertProblem(problems, "given together")

    def test_original_with_parent(self):
        def fn(d):
            d["model_artifact"][1]["derivation"] = "original"
        self.assertProblem(self.mutate(fn), "original artifact has no parent")

    def test_parent_from_unrelated_release(self):
        def fn(d):
            d["model_artifact"].append({"artifact_id": "art.fixture-unfiled.q8", "release_id": "rel.fixture-unfiled",
                                        "parent_artifact_id": "art.fixture-aurora-7b-v1.bf16", "derivation": "quantized",
                                        "lineage_evidence": "unknown", "format": "gguf"})
        self.assertProblem(self.mutate(fn), "same release or the release it derives from")

    def test_artifact_cycle(self):
        def fn(d):
            d["model_artifact"][0].update(derivation="quantized", lineage_evidence="unknown",
                                          parent_artifact_id="art.fixture-aurora-7b-v1.q4km")
        self.assertProblem(self.mutate(fn), "forms a cycle")

    def test_release_cycle(self):
        def fn(d):
            d["model_release"][0]["derived_from_release_id"] = "rel.fixture-aurora-7b-v1-tuned"
        self.assertProblem(self.mutate(fn), "forms a cycle")

    def test_revision_reused_as_hash(self):
        def fn(d):
            d["model_artifact"][0]["repository_revision"] = "1" * 64
        self.assertProblem(self.mutate(fn), "not a content hash")

    def test_offering_artifact_from_other_release(self):
        def fn(d):
            d["model_offering"][2]["release_id"] = "rel.fixture-unfiled"
        self.assertProblem(self.mutate(fn), "belongs to another release")

    def test_pinned_selector_needs_selector(self):
        self.assertProblem(self.mutate(lambda d: d["model_offering"][0].update(api_selector=None)), "needs api_selector")

    def test_api_only_is_not_an_artifact_format(self):
        self.assertProblem(self.mutate(lambda d: d["model_artifact"][0].update(format="api_only")), "format")

    def test_duplicate_v1_id(self):
        def fn(d):
            d["model_offering"][0]["v1_catalog_id"] = "cat.model.fixture-aurora-weights"
        self.assertProblem(self.mutate(fn), "already used")

    def test_conflicting_sources_must_stay_unknown(self):
        self.assertProblem(self.mutate(lambda d: d["artifact_engine_support"][1].update(support="supported")),
                           "resolve to unknown")

    def test_id_length_capped_at_v1_limit(self):
        ok = self.mutate(lambda d: d["model_release"][2].update(release_id="r" * 120))
        self.assertEqual(ok, [])
        self.assertProblem(self.mutate(lambda d: d["model_release"][2].update(release_id="r" * 121)), "3..120")

    def test_unknown_column(self):
        problems = self.mutate(lambda d: d["model_release"][0].update(parameters_b=7))
        self.assertProblem(problems, "unknown column parameters_b")

    def test_non_v1_override(self):
        problems = self.mutate(lambda d: d["model_offering"][0]["spec_overrides"].update(batch=True))
        self.assertProblem(problems, "non-v1 keys ['batch']")


class EngineSupport(unittest.TestCase):
    def test_public_resolution(self):
        doc = fixture("public-evidence.json")
        llama = ("inference-llama-cpp", "v0.7.0")
        vllm = ("inference-vllm", "v0.31.0")
        qwen = "art.qwen.qwen3-8b.b968826.safetensors"
        gguf = "art.bartowski.smollm2-135m-instruct-gguf.09816ac.f16"
        # complete GGUF-only loader list: Safetensors is unsupported on llama.cpp v0.7.0
        self.assertEqual(mh.resolve_engine_support(doc, qwen, *llama), ("unsupported", "complete_list_omission"))
        # GGUF listed: necessary but not sufficient, so unknown
        self.assertEqual(mh.resolve_engine_support(doc, gguf, *llama), ("unknown", "format_listed_only"))
        # vLLM list is unmarked: omission of GGUF is unknown, never unsupported
        self.assertEqual(mh.resolve_engine_support(doc, gguf, *vllm), ("unknown", "unmarked_list_omission"))
        self.assertEqual(mh.resolve_engine_support(doc, qwen, "inference-tgi", "v3.3.7"),
                         ("unknown", "engine_not_catalogued"))

    def test_explicit_statements(self):
        doc = fixture("synthetic.json")
        bf16 = "art.fixture-aurora-7b-v1.bf16"
        eng = ("cat.inference_engine.fixture", "2026.10-demo")
        self.assertEqual(mh.resolve_engine_support(doc, bf16, *eng, backend="cuda"), ("supported", "explicit_reproduced"))
        # a CUDA reproduction says nothing about ROCm
        self.assertEqual(mh.resolve_engine_support(doc, bf16, *eng, backend="rocm"), ("unknown", "format_listed_only"))
        self.assertEqual(mh.resolve_engine_support(doc, "art.fixture-aurora-7b-v1.q4km", "cat.inference_engine.fixture-gguf",
                                                   "1.0.0"), ("unknown", "explicit_conflicting_sources"))

    def test_engine_rows_from_v1_contract_example(self):
        engine = next(i for i in v1_item("contract-example-items.json") if i["kind"] == "inference_engine")
        head, formats = mh.engine_rows_from_v1(engine, list_complete=False)
        self.assertEqual(head["engine_ref"], "cat.inference_engine.fixture")
        self.assertEqual([f["format"] for f in formats], ["safetensors"])
        with self.assertRaises(ValueError):
            mh.engine_rows_from_v1({"kind": "model"}, False)


class V1Mapping(unittest.TestCase):
    def test_round_trip_real_public_v1_proposal(self):
        item = v1_item("t1-model-sonnet55-anthropic.json")
        doc = mh.empty_document(False)
        result = mh.import_v1_model(doc, item, "rel.anthropic.claude-sonnet-5-5")
        self.assertEqual(mh.validate(doc), [])
        self.assertEqual(result["overrides"], {})
        projected, problems = mh.project_v1_model(doc, result["offering_link_id"])
        self.assertEqual(problems, [])
        self.assertEqual(projected, item)

    def test_round_trip_contract_example_model(self):
        item = next(i for i in v1_item("contract-example-items.json") if i["kind"] == "model")
        doc = mh.empty_document(True)
        result = mh.import_v1_model(doc, item)
        self.assertEqual(mh.validate(doc), [])
        self.assertIsNone(doc["model_release"][0].get("family_id"))
        self.assertEqual(mh.project_v1_model(doc, result["offering_link_id"]), (item, []))

    def test_public_fixture_holds_exact_import(self):
        doc = fixture("public-evidence.json")
        fresh = mh.empty_document(False)
        mh.import_v1_model(fresh, v1_item("t1-model-sonnet55-anthropic.json"), "rel.anthropic.claude-sonnet-5-5")
        self.assertIn(fresh["model_release"][0], doc["model_release"])
        self.assertIn(fresh["model_offering"][0], doc["model_offering"])

    def test_second_route_keeps_release_and_records_overrides(self):
        item = v1_item("t1-model-sonnet55-anthropic.json")
        doc = mh.empty_document(False)
        mh.import_v1_model(doc, item, "rel.x")
        other = copy.deepcopy(item)
        other["id"] = "cat.model.sonnet55_bedrock_fixture"
        other["spec"]["provider_ref"] = "cat.model_provider.aws_bedrock"
        other["spec"]["max_output_tokens"] = 64000  # invented route difference, test only
        result = mh.import_v1_model(doc, other, "rel.x")
        self.assertEqual(result["overrides"], {"max_output_tokens": 64000})
        self.assertEqual(len(doc["model_release"]), 1)
        self.assertEqual(doc["model_release"][0]["max_output_tokens"], 128000)
        self.assertEqual(mh.project_v1_model(doc, other["id"]), (other, []))
        self.assertEqual(mh.project_v1_model(doc, item["id"]), (item, []))

    def test_version_mismatch_is_rejected(self):
        item = v1_item("t1-model-sonnet55-anthropic.json")
        doc = mh.empty_document(False)
        mh.import_v1_model(doc, item, "rel.x")
        other = dict(item, id="cat.model.other", version="different")
        with self.assertRaises(ValueError):
            mh.import_v1_model(doc, other, "rel.x")

    def test_projection_refuses_unestablished_offering(self):
        doc = fixture("public-evidence.json")
        item, problems = mh.project_v1_model(doc, "off.anthropic.claude-sonnet-5-5.aws_bedrock")
        self.assertIsNone(item)
        self.assertTrue(any("capability_basis unknown" in p for p in problems), problems)

    def test_projection_never_fabricates_required_fields(self):
        doc = fixture("public-evidence.json")
        doc["model_offering"].append({"offering_link_id": "off.qwen.weights", "release_id": "rel.qwen.qwen3-8b.b968826",
                                      "provider_ref": "cat.model_provider.qwen", "selector_kind": "not_applicable",
                                      "access_mode": "weights", "capability_basis": "offering_evidence",
                                      "origin": "curated"})
        self.assertEqual(mh.validate(doc), [])
        item, problems = mh.project_v1_model(doc, "off.qwen.weights")
        self.assertIsNone(item)
        for fragment in ("spec.context_window_tokens", "spec.max_output_tokens", "status", "updated_at"):
            self.assertTrue(any(fragment in p for p in problems), (fragment, problems))
        self.assertFalse(any("model_formats" in p for p in problems), "formats come from the artifact")

    def test_projection_unions_artifact_formats_and_overrides(self):
        doc = fixture("synthetic.json")
        weights, problems = mh.project_v1_model(doc, "off.fixture-aurora-7b-v1.weights")
        self.assertEqual(problems, [])
        self.assertEqual(weights["id"], "cat.model.fixture-aurora-weights")
        self.assertEqual(weights["spec"]["model_formats"], ["safetensors", "gguf"])
        self.assertEqual(weights["spec"]["supported_precisions"], ["bf16"])  # Q4_K_M has no exact v1 precision
        self.assertEqual(weights["spec"]["access_modes"], ["weights"])
        api, problems = mh.project_v1_model(doc, "off.fixture-aurora-7b-v1.api")
        self.assertEqual(problems, [])
        self.assertEqual(api["spec"]["model_formats"], ["api_only"])
        self.assertEqual(api["spec"]["max_output_tokens"], 512)
        self.assertEqual(api["billing_class"], "metered")
        dedicated, problems = mh.project_v1_model(doc, "off.fixture-aurora-7b-v1.dedicated")
        self.assertIsNone(dedicated)

    def test_import_rejects_other_kinds(self):
        engine = next(i for i in v1_item("contract-example-items.json") if i["kind"] == "inference_engine")
        with self.assertRaises(ValueError):
            mh.import_v1_model(mh.empty_document(True), engine)


@unittest.skipUnless(os.environ.get("PYA_V1_SCHEMA_DIR"), "PYA_V1_SCHEMA_DIR not set")
class V1SchemaConformance(unittest.TestCase):
    def test_projected_items_validate_against_frozen_v1(self):
        schema = MiniSchema(os.environ["PYA_V1_SCHEMA_DIR"])
        cases = [(fixture("synthetic.json"), "off.fixture-aurora-7b-v1.api"),
                 (fixture("synthetic.json"), "off.fixture-aurora-7b-v1.weights"),
                 (fixture("public-evidence.json"), "cat.model.sonnet55_anthropic")]
        for doc, link in cases:
            with self.subTest(link=link):
                item, problems = mh.project_v1_model(doc, link)
                self.assertEqual(problems, [])
                self.assertEqual(schema.errors(item), [])

    def test_mini_validator_detects_violations(self):
        schema = MiniSchema(os.environ["PYA_V1_SCHEMA_DIR"])
        item = v1_item("t1-model-sonnet55-anthropic.json")
        bad = copy.deepcopy(item)
        del bad["spec"]["max_output_tokens"]
        bad["spec"]["model_formats"] = ["gguf", "gguf"]
        bad["extra"] = 1
        errors = schema.errors(bad)
        self.assertTrue(any("missing max_output_tokens" in e for e in errors), errors)
        self.assertTrue(any("not unique" in e for e in errors), errors)
        self.assertTrue(any("unexpected property extra" in e for e in errors), errors)


class SqlSchema(unittest.TestCase):
    def test_sql_columns_match_reference_tables(self):
        text = SQL_PATH.read_text(encoding="utf-8")
        for table, columns in mh.TABLES.items():
            with self.subTest(table=table):
                body = re.search(rf"CREATE TABLE {table} \((.*?)\n\);", text, re.S).group(1)
                names = [m.group(1) for m in re.finditer(r"^\s{4}([a-z_0-9]+)\s", body, re.M)
                         if m.group(1) not in ("UNIQUE", "CHECK", "PRIMARY", "FOREIGN")]
                self.assertEqual(names, list(columns))

    def test_fixtures_load_and_views_match_python(self):
        for name in ("synthetic.json", "public-evidence.json"):
            with self.subTest(name=name):
                doc = fixture(name)
                conn = sqlite_db(doc)
                for aid, state in conn.execute("SELECT artifact_id, identity_state FROM model_artifact_identity"):
                    self.assertEqual(state, mh.artifact_identity_state(doc, aid))
                rows = conn.execute("SELECT artifact_id, engine_ref, engine_version, support, basis "
                                    "FROM artifact_engine_resolution").fetchall()
                self.assertEqual(len(rows), len(doc["model_artifact"]) * len(doc["engine_format_list"]))
                for aid, eng, ver, support, basis in rows:
                    self.assertEqual((support, basis), mh.resolve_engine_support(doc, aid, eng, ver))
                walk = conn.execute("SELECT count(DISTINCT release_id) FROM model_hierarchy_walk").fetchone()[0]
                self.assertEqual(walk, len(doc["model_release"]))

    def test_constraints_reject_bad_rows(self):
        conn = sqlite_db(fixture("synthetic.json"))
        bad = {
            "bad sha": "INSERT INTO model_artifact_file (artifact_id, path, role, sha256, hash_source) "
                       "VALUES ('art.fixture-aurora-7b-v1.bf16', 'x', 'other', 'XYZ', 'local_observation')",
            "hash without source": "INSERT INTO model_artifact_file (artifact_id, path, role, sha256) VALUES "
                                   "('art.fixture-aurora-7b-v1.bf16', 'y', 'other', '" + "a" * 64 + "')",
            "original with parent": "INSERT INTO model_artifact (artifact_id, release_id, parent_artifact_id, "
                                    "derivation, lineage_evidence, format) VALUES ('art.z', 'rel.fixture-unfiled', "
                                    "'art.fixture-aurora-7b-v1.bf16', 'original', 'publisher', 'gguf')",
            "api_only artifact": "INSERT INTO model_artifact (artifact_id, release_id, derivation, lineage_evidence, "
                                 "format) VALUES ('art.w', 'rel.fixture-unfiled', 'original', 'publisher', 'api_only')",
            "artifact of other release": "INSERT INTO model_offering (offering_link_id, release_id, artifact_id, "
                                         "provider_ref, selector_kind, access_mode, capability_basis, origin) VALUES "
                                         "('off.bad', 'rel.fixture-unfiled', 'art.fixture-aurora-7b-v1.q4km', 'p', "
                                         "'unknown', 'api', 'unknown', 'curated')",
            "id over 120": "INSERT INTO model_family (family_id, display_name) VALUES ('" + "f" * 121 + "', 'x')",
            "unknown release": "INSERT INTO model_artifact (artifact_id, release_id, derivation, lineage_evidence, "
                               "format) VALUES ('art.v', 'rel.missing', 'original', 'publisher', 'gguf')",
            "duplicate v1 id": "INSERT INTO model_offering (offering_link_id, release_id, provider_ref, selector_kind, "
                               "access_mode, capability_basis, origin, v1_catalog_id) VALUES ('off.dup', "
                               "'rel.fixture-unfiled', 'p', 'unknown', 'api', 'unknown', 'curated', "
                               "'cat.model.fixture-aurora-weights')",
            "conflict marked supported": "INSERT INTO artifact_engine_support VALUES ('art.fixture-aurora-7b-v1.bf16', "
                                         "'e', '1', 'unscoped', 'supported', 'conflicting_sources', 'not_verified', "
                                         "'https://example.invalid', '2026-12-03T00:00:00Z', NULL)",
            "pinned selector missing": "INSERT INTO model_offering (offering_link_id, release_id, provider_ref, "
                                       "selector_kind, access_mode, capability_basis, origin) VALUES ('off.p', "
                                       "'rel.fixture-unfiled', 'p', 'pinned_snapshot', 'api', 'unknown', 'curated')",
        }
        for label, statement in bad.items():
            with self.subTest(label=label):
                with self.assertRaises(sqlite3.IntegrityError):
                    conn.execute(statement)


@unittest.skipUnless(os.environ.get("PYA_PG_BIN"), "PYA_PG_BIN not set")
class PostgresSchema(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bin = Path(os.environ["PYA_PG_BIN"])
        cls.tmp = Path(tempfile.mkdtemp(prefix="mh-pg-"))
        cls.data = cls.tmp / "data"
        subprocess.run([cls.bin / "initdb", "-D", cls.data, "-U", "postgres", "-A", "trust", "--no-sync"],
                       check=True, capture_output=True)
        subprocess.run([cls.bin / "pg_ctl", "-D", cls.data, "-w", "-l", cls.tmp / "log", "-o",
                        f"-k {cls.tmp} -c listen_addresses='' -p 55437", "start"], check=True, capture_output=True)

    @classmethod
    def tearDownClass(cls):
        subprocess.run([cls.bin / "pg_ctl", "-D", cls.data, "-m", "immediate", "stop"], capture_output=True)
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def psql(self, sql, expect_ok=True):
        proc = subprocess.run([self.bin / "psql", "-h", self.tmp, "-p", "55437", "-U", "postgres", "-d", "postgres",
                               "-X", "-q", "-A", "-t", "-v", "ON_ERROR_STOP=1"], input=sql, text=True,
                              capture_output=True)
        if expect_ok:
            self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc

    @staticmethod
    def literal(value):
        if value is None:
            return "NULL"
        if isinstance(value, bool):
            return "TRUE" if value else "FALSE"
        if isinstance(value, (int, float)):
            return repr(value)
        return "'" + str(value).replace("'", "''") + "'"

    def inserts(self, doc):
        out = ["SET search_path TO model_hierarchy;"]
        for table in mh.TABLE_ORDER:
            rows = mh.table_rows(doc, table)
            if table == "model_release":
                rows.sort(key=lambda r: r["derived_from_release_id"] is not None)
            if table == "model_artifact":
                rows.sort(key=lambda r: r["parent_artifact_id"] is not None)
            for row in rows:
                out.append(f"INSERT INTO {table} ({', '.join(row)}) VALUES "
                           f"({', '.join(self.literal(v) for v in row.values())});")
        return "\n".join(out)

    def test_ddl_fixtures_and_views(self):
        self.psql("DROP SCHEMA IF EXISTS model_hierarchy CASCADE;\n" + SQL_PATH.read_text(encoding="utf-8"))
        for name in ("synthetic.json", "public-evidence.json"):
            doc = fixture(name)
            self.psql("BEGIN;\n" + self.inserts(doc) + "\nCOMMIT;")
        doc_rows = {}
        for name in ("synthetic.json", "public-evidence.json"):
            doc = fixture(name)
            for a in doc["model_artifact"]:
                for lst in doc["engine_format_list"]:
                    doc_rows[(a["artifact_id"], lst["engine_ref"], lst["engine_version"])] = \
                        mh.resolve_engine_support(doc, a["artifact_id"], lst["engine_ref"], lst["engine_version"])
        out = self.psql("SET search_path TO model_hierarchy; SELECT artifact_id||'|'||engine_ref||'|'||engine_version"
                        "||'|'||support||'|'||basis FROM artifact_engine_resolution;").stdout
        seen = 0
        for line in out.split():
            aid, eng, ver, support, basis = line.split("|")
            if (aid, eng, ver) in doc_rows:  # cross-fixture pairs are also produced; compare same-document ones
                self.assertEqual((support, basis), doc_rows[(aid, eng, ver)])
                seen += 1
        self.assertEqual(seen, len(doc_rows))
        bad = self.psql("SET search_path TO model_hierarchy; INSERT INTO model_artifact_file (artifact_id, path, role,"
                        " sha256, hash_source) VALUES ('art.fixture-aurora-7b-v1.bf16','z','other','XYZ',"
                        "'local_observation');", expect_ok=False)
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn("check constraint", bad.stderr)


if __name__ == "__main__":
    unittest.main()
