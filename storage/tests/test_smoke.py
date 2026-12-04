"""Live smoke tests: load the frozen v1 DDL plus the draft into a throwaway
PostgreSQL cluster and exercise import, publication, immutability and search.

Run: PG_BIN=/path/to/postgres/bin python3 -m unittest discover -s storage/tests -v
Set STORAGE_REQUIRE_PG=1 to fail (instead of skip) when binaries are missing.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import os
import time
import unittest
from pathlib import Path

import pgharness
from pgharness import SqlError, TempCluster, dollar

V1 = pgharness.STORAGE / "vendor" / "contracts-v1"
CLUSTER: TempCluster | None = None
_db_counter = itertools.count(1)


def load(name: str) -> dict:
    return json.loads((V1 / "examples" / name).read_text(encoding="utf-8"))


def setUpModule() -> None:
    global CLUSTER
    if not pgharness.binaries_available():
        if os.environ.get("STORAGE_REQUIRE_PG") == "1":
            raise RuntimeError("PostgreSQL binaries not found (set PG_BIN)")
        raise unittest.SkipTest("PostgreSQL binaries not found (set PG_BIN)")
    CLUSTER = TempCluster()
    CLUSTER.start()
    CLUSTER.sql("CREATE DATABASE store_template;")
    CLUSTER.sql_file(pgharness.V1_SQL, "store_template")
    for path in pgharness.DDL_FILES:
        CLUSTER.sql_file(path, "store_template")


def tearDownModule() -> None:
    if CLUSTER is not None:
        CLUSTER.stop()


class StoreTest(unittest.TestCase):
    """Each test gets a fresh database cloned from the loaded template."""

    def setUp(self) -> None:
        self.db = f"t{next(_db_counter)}"
        CLUSTER.sql(f"CREATE DATABASE {self.db} TEMPLATE store_template;")

    def tearDown(self) -> None:
        CLUSTER.sql(f"DROP DATABASE {self.db};")

    def q(self, statement: str) -> str:
        return CLUSTER.sql(statement, self.db)

    def json_q(self, statement: str):
        return json.loads(self.q(statement))

    def assertSqlError(self, statement: str, fragment: str) -> None:
        with self.assertRaises(SqlError) as ctx:
            self.q(statement)
        self.assertIn(fragment, ctx.exception.stderr)

    # helpers -------------------------------------------------------------
    def import_and_publish_catalog(self, doc: dict | None = None) -> dict:
        doc = doc or load("catalog.json")
        return self.json_q(f"""
            SELECT catalog_store.publish_v1_catalog_snapshot(
                {dollar(doc['id'], 'i')}, {doc['revision']}, {dollar(doc['captured_at'], 't')},
                catalog_store.import_v1_catalog_snapshot({dollar(json.dumps(doc))}::jsonb));""")

    def stored_body(self, table: str, where: str) -> str:
        return self.q(f"SELECT body::text FROM ai_builder.{table} WHERE {where};")


class LoadTest(StoreTest):
    def test_server_meets_floor_and_objects_exist(self):
        major = int(CLUSTER.server_version().split(".")[0])
        self.assertGreaterEqual(major, 15)
        tables = self.q("SELECT count(*) FROM pg_tables WHERE schemaname = 'catalog_store';")
        self.assertEqual(tables, "21")
        kinds = self.q("SELECT count(*) FROM catalog_store.kind_registry;")
        self.assertEqual(kinds, "29")


class RoundTripTest(StoreTest):
    def test_catalog_snapshot_round_trip(self):
        original = load("catalog.json")
        result = self.import_and_publish_catalog(original)
        self.assertTrue(result["created"])
        body_text = self.stored_body("catalog_snapshots", "id = 'catalog.fixture.1'")
        self.assertEqual(json.loads(body_text), original)
        self.assertEqual(result["body_jsonb_sha256"], hashlib.sha256(body_text.encode("utf-8")).hexdigest())
        self.assertEqual(self.q("SELECT catalog_store.verify_v1_catalog_snapshot('catalog.fixture.1');"), "t")
        self.assertEqual(self.q("SELECT count(*) FROM catalog_store.snapshot_members;"), "29")
        self.assertEqual(self.q("SELECT count(*) FROM catalog_store.evidence;"), "29")

    def test_pricebook_round_trip_bound_to_snapshot(self):
        self.import_and_publish_catalog()
        original = load("pricebook.json")
        result = self.json_q(f"""
            SELECT catalog_store.publish_v1_pricebook(
                'prices.fixture.1', 1, '{original['captured_at']}',
                catalog_store.import_v1_pricebook({dollar(json.dumps(original))}::jsonb),
                'catalog.fixture.1');""")
        self.assertTrue(result["created"])
        self.assertEqual(json.loads(self.stored_body("pricebooks", "id = 'prices.fixture.1'")), original)
        # Exact decimal scale survives; numeric copy is queryable.
        self.assertEqual(self.q("SELECT amount || '|' || amount_numeric FROM catalog_store.price_rates "
                                "WHERE id = 'rate.compute_profile.fixture';"), "0.80|0.80")

    def test_ruleset_round_trip(self):
        original = load("ruleset.json")
        result = self.json_q(f"""
            SELECT catalog_store.publish_v1_ruleset(
                'rules.fixture.1', '1.0.0', '{original['published_at']}',
                catalog_store.import_v1_ruleset({dollar(json.dumps(original))}::jsonb));""")
        self.assertTrue(result["created"])
        self.assertEqual(
            json.loads(self.stored_body("rulesets", "id = 'rules.fixture.1' AND version = '1.0.0'")),
            original)
        self.assertEqual(self.q("SELECT count(*) FROM catalog_store.rules;"), "45")

    def test_dependency_graph_round_trip(self):
        original = load("dependency-graph.json")
        result = self.json_q(f"""
            SELECT catalog_store.publish_v1_dependency_graph(
                'dependencies.core.1', 1,
                catalog_store.import_v1_dependency_graph({dollar(json.dumps(original))}::jsonb));""")
        self.assertTrue(result["created"])
        self.assertEqual(
            json.loads(self.stored_body("dependency_graphs", "id = 'dependencies.core.1'")), original)

    def test_reimport_is_idempotent(self):
        doc = load("ruleset.json")
        first = self.json_q(f"SELECT catalog_store.import_v1_ruleset({dollar(json.dumps(doc))}::jsonb);")
        second = self.json_q(f"SELECT catalog_store.import_v1_ruleset({dollar(json.dumps(doc))}::jsonb);")
        self.assertEqual(first, second)
        self.assertEqual(self.q("SELECT max(rule_revision) FROM catalog_store.rules;"), "1")


class PublicationTest(StoreTest):
    def test_republish_identical_is_noop_and_different_is_refused(self):
        first = self.import_and_publish_catalog()
        again = self.import_and_publish_catalog()
        self.assertFalse(again["created"])
        self.assertEqual(first["wire_sha256"], again["wire_sha256"])
        self.assertSqlError(
            "SELECT catalog_store.publish_v1_catalog_snapshot('catalog.fixture.1', 1, "
            "'2026-10-16T09:00:00Z', '[{\"id\":\"cat.workload.fixture\",\"version\":\"2026.10-demo\"}]');",
            "already exists with different content")

    def test_new_item_version_and_second_snapshot_leave_first_unchanged(self):
        self.import_and_publish_catalog()
        before = self.stored_body("catalog_snapshots", "id = 'catalog.fixture.1'")
        self.q("""
            INSERT INTO catalog_store.item_versions
                (item_id, version, tier, name, status, billing_class, spec, updated_at)
            SELECT item_id, '2026.11-demo', tier, name || ' (revised)', 'preview', billing_class,
                   spec || '{"concurrency": 4}', '2026-11-01T00:00:00Z'
            FROM catalog_store.item_versions WHERE item_id = 'cat.workload.fixture';
            INSERT INTO catalog_store.evidence (item_id, version, ordinal, checked_at, verification_status, notes)
            VALUES ('cat.workload.fixture', '2026.11-demo', 1, '2026-11-01T00:00:00Z', 'user_supplied',
                    'FICTIONAL TEST FIXTURE.');""")
        members = self.json_q("""
            SELECT jsonb_agg(jsonb_build_object('id', item_id,
                     'version', CASE WHEN item_id = 'cat.workload.fixture' THEN '2026.11-demo' ELSE version END)
                     ORDER BY ordinal)
            FROM catalog_store.snapshot_members WHERE snapshot_id = 'catalog.fixture.1';""")
        self.q(f"SELECT catalog_store.publish_v1_catalog_snapshot('catalog.fixture.2', 2, "
               f"'2026-11-01T00:00:00Z', {dollar(json.dumps(members))}::jsonb);")
        self.assertEqual(self.stored_body("catalog_snapshots", "id = 'catalog.fixture.1'"), before)
        second = json.loads(self.stored_body("catalog_snapshots", "id = 'catalog.fixture.2'"))
        self.assertEqual(second["items"][0]["version"], "2026.11-demo")
        self.assertEqual(second["items"][0]["spec"]["concurrency"], 4)
        self.assertEqual(
            self.q("SELECT string_agg(snapshot_id || ':' || version, ',' ORDER BY snapshot_id) "
                   "FROM catalog_store.item_version_publications WHERE item_id = 'cat.workload.fixture';"),
            "catalog.fixture.1:2026.10-demo,catalog.fixture.2:2026.11-demo")

    def test_publish_refusals(self):
        self.import_and_publish_catalog()
        cases = {
            "'[]'": "non-empty JSON array",
            "'[{\"id\":\"cat.workload.fixture\"}]'": "valid version",
            "'[{\"id\":\"cat.workload.fixture\",\"version\":\"2026.10-demo\"},"
            "{\"id\":\"cat.workload.fixture\",\"version\":\"2026.10-demo\"}]'": "more than once",
            "'[{\"id\":\"cat.workload.fixture\",\"version\":\"9.9\"}]'": "unknown item version",
        }
        for members, fragment in cases.items():
            with self.subTest(fragment=fragment):
                self.assertSqlError(
                    f"SELECT catalog_store.publish_v1_catalog_snapshot('catalog.bad', 1, now(), {members});",
                    fragment)

    def test_item_without_provenance_is_refused(self):
        self.q("""
            INSERT INTO catalog_store.items (id, kind) VALUES ('cat.tool.noevidence', 'tool');
            INSERT INTO catalog_store.item_versions
                (item_id, version, tier, name, status, billing_class, spec, updated_at)
            VALUES ('cat.tool.noevidence', '1', 'T3', 'FICTIONAL Tool', 'active', 'free', '{}', now());""")
        self.assertSqlError(
            "SELECT catalog_store.publish_v1_catalog_snapshot('catalog.bad', 1, now(), "
            "'[{\"id\":\"cat.tool.noevidence\",\"version\":\"1\"}]');",
            "has no provenance")

    def test_vnext_kind_is_withheld_from_v1(self):
        self.q("""
            INSERT INTO catalog_store.contract_versions VALUES ('vnext-draft@0.1.0', 'vnext-draft', '0.1.0', false);
            INSERT INTO catalog_store.kind_registry (kind, introduced_in) VALUES ('model_family', 'vnext-draft@0.1.0');
            INSERT INTO catalog_store.items (id, kind) VALUES ('fam.fictional', 'model_family');
            INSERT INTO catalog_store.item_versions
                (item_id, version, tier, name, status, billing_class, spec, updated_at)
            VALUES ('fam.fictional', '1', 'T1', 'FICTIONAL Family', 'active', 'unknown', '{}', now());
            INSERT INTO catalog_store.evidence (item_id, version, ordinal, checked_at, verification_status)
            VALUES ('fam.fictional', '1', 1, now(), 'unverified');""")
        self.assertSqlError(
            "SELECT catalog_store.publish_v1_catalog_snapshot('catalog.bad', 1, now(), "
            "'[{\"id\":\"fam.fictional\",\"version\":\"1\"}]');",
            "outside v1")

    def test_pricebook_rate_outside_snapshot_is_refused(self):
        doc = load("catalog.json")
        doc_small = {**doc, "id": "catalog.small", "items": [doc["items"][0]]}
        self.json_q(f"SELECT catalog_store.import_v1_catalog_snapshot({dollar(json.dumps(doc))}::jsonb);")
        self.import_and_publish_catalog(doc_small)
        refs = self.q(f"SELECT catalog_store.import_v1_pricebook({dollar(json.dumps(load('pricebook.json')))}::jsonb);")
        self.assertSqlError(
            f"SELECT catalog_store.publish_v1_pricebook('prices.bad', 1, now(), {dollar(refs)}::jsonb, 'catalog.small');",
            "is not in catalog snapshot")

    def test_publish_requires_read_committed(self):
        self.import_and_publish_catalog()
        self.assertSqlError(
            "BEGIN ISOLATION LEVEL REPEATABLE READ;"
            "SELECT catalog_store.publish_v1_catalog_snapshot('catalog.rr', 1, now(), "
            "'[{\"id\":\"cat.workload.fixture\",\"version\":\"2026.10-demo\"}]');",
            "requires READ COMMITTED")


class AdoptionTest(StoreTest):
    """Snapshots that already exist in ai_builder are adopted, never rewritten."""

    def seed_existing(self, doc: dict) -> str:
        self.q(f"INSERT INTO ai_builder.catalog_snapshots (id, revision, captured_at, body) VALUES "
               f"({dollar(doc['id'], 'i')}, {doc['revision']}, {dollar(doc['captured_at'], 't')}, "
               f"{dollar(json.dumps(doc))}::jsonb);")
        return self.stored_body("catalog_snapshots", f"id = {dollar(doc['id'], 'i')}")

    def test_existing_snapshot_adopted_with_bytes_and_digest_unchanged(self):
        before = self.seed_existing(load("catalog.json"))
        ctid_before = self.q("SELECT xmin::text FROM ai_builder.catalog_snapshots WHERE id = 'catalog.fixture.1';")
        result = self.json_q("SELECT catalog_store.adopt_v1_catalog_snapshot('catalog.fixture.1');")
        self.assertTrue(result["created"])
        self.assertEqual(self.stored_body("catalog_snapshots", "id = 'catalog.fixture.1'"), before)
        self.assertEqual(
            self.q("SELECT xmin::text FROM ai_builder.catalog_snapshots WHERE id = 'catalog.fixture.1';"),
            ctid_before, "stored row was rewritten")
        self.assertEqual(result["body_jsonb_sha256"], hashlib.sha256(before.encode("utf-8")).hexdigest())
        self.assertEqual(self.q("SELECT body_jsonb_sha256 FROM catalog_store.snapshot_publications;"), result["body_jsonb_sha256"])
        again = self.json_q("SELECT catalog_store.adopt_v1_catalog_snapshot('catalog.fixture.1');")
        self.assertFalse(again["created"])
        # A later publish of the same id and members is recognized as identical.
        republish = self.import_and_publish_catalog()
        self.assertFalse(republish["created"])

    def test_non_reproducible_snapshot_is_refused_and_left_alone(self):
        doc = load("catalog.json")
        doc["items"][0]["updated_at"] = "2026-10-16T11:00:00+02:00"
        before = self.seed_existing(doc)
        self.assertSqlError("SELECT catalog_store.adopt_v1_catalog_snapshot('catalog.fixture.1');",
                            "cannot be reproduced exactly")
        self.assertEqual(self.stored_body("catalog_snapshots", "id = 'catalog.fixture.1'"), before)
        self.assertEqual(self.q("SELECT count(*) FROM catalog_store.item_versions;"), "0")


class WireBytesTest(StoreTest):
    """Served bytes are stored, not re-serialized; digest meanings stay distinct."""

    CATALOG_FILE = V1 / "examples" / "catalog.json"

    def wire(self, kind: str, doc_id: str, version: str) -> tuple[str, bytes, str]:
        row = self.q(f"SELECT origin || '|' || encode(wire_bytes, 'hex') || '|' || wire_sha256 "
                     f"FROM catalog_store.wire_artifact('{kind}', '{doc_id}', '{version}');")
        origin, hexed, digest = row.split("|")
        return origin, bytes.fromhex(hexed), digest

    def test_publish_stores_generated_bytes_and_retry_keeps_them(self):
        first = self.import_and_publish_catalog()
        origin, data, digest = self.wire("catalog_snapshot", "catalog.fixture.1", "1")
        self.assertEqual(origin, "generated")
        self.assertEqual(digest, hashlib.sha256(data).hexdigest())
        self.assertEqual(first["wire_sha256"], digest)
        self.assertEqual(json.loads(data), load("catalog.json"))
        self.assertNotIn("received_wire_sha256", first)
        xmin = self.q("SELECT xmin::text FROM catalog_store.wire_artifacts;")
        retry = self.import_and_publish_catalog()
        self.assertFalse(retry["created"])
        self.assertEqual(retry["wire_sha256"], digest)
        self.assertEqual(self.wire("catalog_snapshot", "catalog.fixture.1", "1")[1], data)
        self.assertEqual(self.q("SELECT xmin::text FROM catalog_store.wire_artifacts;"), xmin)
        self.assertEqual(self.q("SELECT catalog_store.verify_wire_artifacts('catalog_snapshot', 'catalog.fixture.1', '1');"), "t")

    def test_two_encodings_of_same_json(self):
        pretty = self.CATALOG_FILE.read_bytes()
        compact = json.dumps(json.loads(pretty), sort_keys=True, separators=(",", ":")).encode("utf-8")
        self.assertNotEqual(pretty, compact)
        manifest_sha = "2e9120db823faef3e1e330a7d2e8067b3ab064328e2faed699d15cf41880fbf8"
        self.assertEqual(hashlib.sha256(pretty).hexdigest(), manifest_sha)
        # The pre-existing v1 row was stored from the compact encoding; the original
        # artifact bytes (pretty, with the upstream manifest digest) are supplied.
        self.q(f"INSERT INTO ai_builder.catalog_snapshots (id, revision, captured_at, body) VALUES "
               f"('catalog.fixture.1', 1, '2026-10-16T09:00:00Z', {dollar(compact.decode())}::jsonb);")
        self.assertSqlError(
            f"SELECT catalog_store.adopt_v1_catalog_snapshot('catalog.fixture.1', "
            f"decode('{pretty.hex()}', 'hex'), '{'0' * 64}');", "do not match the expected digest")
        result = self.json_q(
            f"SELECT catalog_store.adopt_v1_catalog_snapshot('catalog.fixture.1', "
            f"decode('{pretty.hex()}', 'hex'), '{manifest_sha}');")
        self.assertEqual(result["received_wire_sha256"], manifest_sha)
        self.assertNotEqual(result["wire_sha256"], manifest_sha)
        self.assertNotEqual(result["body_jsonb_sha256"], manifest_sha)
        self.assertNotEqual(result["wire_sha256"], hashlib.sha256(compact).hexdigest())
        origin, served, digest = self.wire("catalog_snapshot", "catalog.fixture.1", "1")
        self.assertEqual((origin, served, digest), ("received", pretty, manifest_sha))
        # The other encoding cannot replace the received bytes ...
        self.assertSqlError(
            f"SELECT catalog_store.record_wire_artifact('catalog_snapshot', 'catalog.fixture.1', '1', "
            f"'received', decode('{compact.hex()}', 'hex'));", "already recorded and differ")
        # ... re-adopting with the same bytes is a no-op ...
        again = self.json_q(
            f"SELECT catalog_store.adopt_v1_catalog_snapshot('catalog.fixture.1', decode('{pretty.hex()}', 'hex'));")
        self.assertFalse(again["created"])
        self.assertEqual(again["received_wire_sha256"], manifest_sha)
        # ... and publishing the same content under the same id is a retry, not a change.
        republish = self.import_and_publish_catalog(json.loads(compact))
        self.assertFalse(republish["created"])
        self.assertEqual(republish["wire_sha256"], result["wire_sha256"])
        self.assertEqual(self.q("SELECT catalog_store.verify_wire_artifacts('catalog_snapshot', 'catalog.fixture.1', '1');"), "t")

    def test_received_bytes_must_decode_to_stored_body(self):
        self.import_and_publish_catalog()
        other = load("catalog.json")
        other["items"][0]["name"] = "different"
        data = json.dumps(other).encode("utf-8")
        self.assertSqlError(
            f"SELECT catalog_store.record_wire_artifact('catalog_snapshot', 'catalog.fixture.1', '1', "
            f"'received', decode('{data.hex()}', 'hex'));", "do not decode to the stored body")
        self.assertSqlError(
            "SELECT catalog_store.record_wire_artifact('catalog_snapshot', 'catalog.fixture.1', '1', "
            "'received', '\\xff00'::bytea);", "not UTF-8 JSON")

    def test_wire_rows_are_immutable(self):
        self.import_and_publish_catalog()
        self.assertSqlError("UPDATE catalog_store.wire_artifacts SET wire_bytes = '\\x7b7d';", "immutable")
        self.assertSqlError("DELETE FROM catalog_store.wire_artifacts;", "immutable")


class ImmutabilityTest(StoreTest):
    def setUp(self):
        super().setUp()
        self.import_and_publish_catalog()

    def test_published_rows_are_frozen(self):
        cases = {
            "UPDATE catalog_store.item_versions SET name = 'x' WHERE item_id = 'cat.workload.fixture';": "is published",
            "DELETE FROM catalog_store.evidence WHERE item_id = 'cat.workload.fixture';": "is published",
            "INSERT INTO catalog_store.evidence (item_id, version, ordinal, checked_at, verification_status) "
            "VALUES ('cat.workload.fixture', '2026.10-demo', 2, now(), 'unverified');": "is published",
            "DELETE FROM catalog_store.snapshot_members;": "immutable",
            "UPDATE catalog_store.snapshot_publications SET revision = 9;": "immutable",
            "TRUNCATE catalog_store.snapshot_members CASCADE;": "immutable",
            "UPDATE catalog_store.items SET kind = 'tool' WHERE id = 'cat.workload.fixture';": "immutable",
        }
        for statement, fragment in cases.items():
            with self.subTest(statement=statement):
                self.assertSqlError(statement, fragment)
        self.assertEqual(self.q("SELECT catalog_store.verify_v1_catalog_snapshot('catalog.fixture.1');"), "t")

    def test_unpublished_draft_is_editable(self):
        self.q("""
            INSERT INTO catalog_store.item_versions
                (item_id, version, tier, name, status, billing_class, spec, updated_at)
            VALUES ('cat.workload.fixture', 'draft', 'T0', 'Draft', 'preview', 'unknown', '{}', now());
            UPDATE catalog_store.item_versions SET name = 'Draft 2'
            WHERE item_id = 'cat.workload.fixture' AND version = 'draft';
            DELETE FROM catalog_store.item_versions
            WHERE item_id = 'cat.workload.fixture' AND version = 'draft';""")

    def test_import_conflict_on_changed_content(self):
        doc = load("catalog.json")
        doc["items"][0]["name"] = "FICTIONAL Workload renamed"
        self.assertSqlError(
            f"SELECT catalog_store.import_v1_catalog_snapshot({dollar(json.dumps(doc))}::jsonb);",
            "already exists with different content")


class ConcurrencyTest(StoreTest):
    def test_edit_waits_for_inflight_publish_then_sees_it(self):
        """An edit racing a publish must not slip in before the members commit."""
        doc = load("catalog.json")
        self.q(f"SELECT catalog_store.import_v1_catalog_snapshot({dollar(json.dumps(doc))}::jsonb);")
        publisher = CLUSTER.popen(
            "BEGIN;"
            "SELECT catalog_store.publish_v1_catalog_snapshot('catalog.race', 1, now(), "
            "'[{\"id\":\"cat.workload.fixture\",\"version\":\"2026.10-demo\"}]');"
            "SELECT pg_sleep(1.5); COMMIT;", self.db)
        time.sleep(0.5)
        started = time.monotonic()
        try:
            self.assertSqlError(
                "UPDATE catalog_store.item_versions SET name = 'raced' "
                "WHERE item_id = 'cat.workload.fixture';", "is published")
            self.assertGreater(time.monotonic() - started, 0.5, "edit did not wait for the publisher")
        finally:
            publisher.wait(timeout=30)
            err = publisher.stderr.read()
            publisher.stdout.close()
            publisher.stderr.close()
        self.assertEqual(publisher.returncode, 0, err)
        self.assertEqual(self.q("SELECT catalog_store.verify_v1_catalog_snapshot('catalog.race');"), "t")


class ValueFidelityTest(StoreTest):
    def test_timestamp_rendering(self):
        rows = self.q("""
            SELECT string_agg(catalog_store.v1_timestamp(t::timestamptz), ',' ORDER BY n)
            FROM (VALUES (1, '2026-10-16T09:00:00Z'), (2, '2026-10-16T11:00:00+02:00'),
                         (3, '2026-10-16T09:00:00.120Z')) AS v (n, t);""")
        self.assertEqual(rows, "2026-10-16T09:00:00Z,2026-10-16T09:00:00Z,2026-10-16T09:00:00.12Z")

    def test_unrepresentable_field_aborts_import(self):
        doc = load("catalog.json")
        doc["items"][0]["unexpected"] = True
        self.assertSqlError(
            f"SELECT catalog_store.import_v1_catalog_snapshot({dollar(json.dumps(doc))}::jsonb);",
            "does not round-trip")
        self.assertEqual(self.q("SELECT count(*) FROM catalog_store.item_versions;"), "0")

    def test_decimal_and_currency_checks(self):
        doc = load("catalog.json")
        self.json_q(f"SELECT catalog_store.import_v1_catalog_snapshot({dollar(json.dumps(doc))}::jsonb);")
        for amount, currency in (("1e3", "USD"), ("-1", "USD"), ("01", "USD"), ("1.0", "usd")):
            with self.subTest(amount=amount, currency=currency):
                self.assertSqlError(f"""
                    INSERT INTO catalog_store.price_rates
                        (id, rate_revision, catalog_item_id, catalog_item_version, meter, amount, currency,
                         valid_from, provenance_checked_at, provenance_verification_status, price_type)
                    VALUES ('rate.bad', 1, 'cat.storage.fixture', '2026.10-demo', 'gpu_hour',
                            '{amount}', '{currency}', now(), now(), 'estimated', 'estimate');""",
                    "violates check constraint")


class SearchTest(StoreTest):
    def test_item_level_queries(self):
        self.import_and_publish_catalog()
        self.assertEqual(
            self.q("SELECT count(*) FROM catalog_store.items WHERE kind = 'model';"), "1")
        spec_hits = self.q("SELECT count(*) FROM catalog_store.item_versions "
                           "WHERE spec @> '{\"workload_type\": \"agentic\"}';")
        self.assertEqual(spec_hits, "1")
        self.assertEqual(
            self.q("SELECT count(*) FROM catalog_store.evidence WHERE verification_status = 'user_supplied';"),
            self.q("SELECT count(*) FROM jsonb_path_query("
                   "(SELECT body FROM ai_builder.catalog_snapshots WHERE id = 'catalog.fixture.1'), "
                   "'$.items[*].provenance[*] ? (@.verification_status == \"user_supplied\")');"))

    def test_link_kind_check(self):
        self.import_and_publish_catalog()
        model = self.q("SELECT item_id || '|' || version FROM catalog_store.item_versions v "
                       "JOIN catalog_store.items i ON i.id = v.item_id WHERE i.kind = 'model' LIMIT 1;")
        provider = self.q("SELECT id FROM catalog_store.items WHERE kind = 'model_provider' LIMIT 1;")
        tool = self.q("SELECT id FROM catalog_store.items WHERE kind = 'tool' LIMIT 1;")
        # Published model versions are frozen, so add a draft version to link from.
        mid, _ = model.split("|")
        self.q(f"""
            INSERT INTO catalog_store.item_versions
                (item_id, version, tier, name, status, billing_class, spec, updated_at)
            VALUES ('{mid}', 'draft', 'T1', 'Draft model', 'preview', 'unknown', '{{}}', now());
            INSERT INTO catalog_store.item_links (from_item_id, from_version, link_type, to_item_id)
            VALUES ('{mid}', 'draft', 'provided_by', '{provider}');""")
        self.assertSqlError(f"""
            INSERT INTO catalog_store.item_links (from_item_id, from_version, link_type, to_item_id)
            VALUES ('{mid}', 'draft', 'provided_by', '{tool}');""", "expects model -> model_provider")


class RolesTest(StoreTest):
    def test_roles_are_least_privilege(self):
        CLUSTER.sql_file(pgharness.ROLES_SQL, self.db)
        checks = self.q("""
            SELECT concat_ws(',',
              has_table_privilege('catalog_store_reader', 'catalog_store.items', 'INSERT'),
              has_table_privilege('catalog_store_editor', 'catalog_store.items', 'UPDATE'),
              has_table_privilege('catalog_store_editor', 'catalog_store.snapshot_members', 'INSERT'),
              has_table_privilege('catalog_store_publisher', 'catalog_store.snapshot_members', 'DELETE'),
              has_table_privilege('catalog_store_publisher', 'ai_builder.catalog_snapshots', 'UPDATE'),
              has_function_privilege('catalog_store_editor',
                  'catalog_store.publish_v1_catalog_snapshot(text,bigint,timestamptz,jsonb)', 'EXECUTE'),
              has_function_privilege('catalog_store_publisher',
                  'catalog_store.publish_v1_catalog_snapshot(text,bigint,timestamptz,jsonb)', 'EXECUTE'));""")
        self.assertEqual(checks, "f,t,f,f,f,f,t")
        # The publisher role can actually publish end to end.
        doc = load("catalog.json")
        self.q(f"SELECT catalog_store.import_v1_catalog_snapshot({dollar(json.dumps(doc))}::jsonb);")
        out = self.q("SET ROLE catalog_store_publisher;"
                     "SELECT catalog_store.publish_v1_catalog_snapshot('catalog.role', 1, now(), "
                     "'[{\"id\":\"cat.workload.fixture\",\"version\":\"2026.10-demo\"}]') ->> 'created';")
        self.assertEqual(out, "true")


class WalkthroughTest(StoreTest):
    def test_example_walkthrough_runs(self):
        out = self.q((pgharness.STORAGE / "examples" / "publish_walkthrough.sql").read_text())
        self.assertIn("walkthrough ok", out)


if __name__ == "__main__":
    unittest.main()
