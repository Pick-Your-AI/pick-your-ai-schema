"""Offline tests for the registries proposal (standard library only).

Run from the repository root:
    python3 -m unittest discover -s registries/tests -v

The reproducibility test reads the public research repository at the pinned
commit when PYA_RESEARCH_ROOT (or ../pick-your-ai-research next to this
checkout) holds that object; otherwise it is skipped and says so.
"""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE / "tools"))
import registry as rg  # noqa: E402

MIG = BASE / "migrations"
CHECK = BASE / "checks" / "research-016081266526.crosswalk.json"
PINNED = "01608126652bd67bafd61763039a2e2d9ffaf8e1"
TABLES = ["organization", "organization_alias", "catalog_organization_link", "license",
          "license_expression", "license_expression_term", "catalog_license_assertion",
          "region", "currency", "rate_meter", "legacy_value_mapping"]


def db(*files):
    con = sqlite3.connect(":memory:")
    con.execute("PRAGMA foreign_keys = ON")
    for f in files:
        con.executescript((MIG / f).read_text(encoding="utf-8"))
    return con


UP = ("0001_registries.up.sql", "0002_seed.sql", "0003_backfill_research_016081266526.sql")


class SeedTests(unittest.TestCase):
    def setUp(self):
        self.reg = rg.Registry()

    def test_seed_files_have_no_problems(self):
        self.assertEqual(self.reg.problems(), [])

    def test_generated_seed_sql_is_current(self):
        self.assertEqual((MIG / "0002_seed.sql").read_text(encoding="utf-8"), rg.seed_sql(self.reg))

    def test_generated_backfill_sql_is_current(self):
        report = json.loads(CHECK.read_text(encoding="utf-8"))
        self.assertEqual((MIG / "0003_backfill_research_016081266526.sql").read_text(encoding="utf-8"),
                         rg.backfill_sql(report))

    def test_v1_meter_rows_match_frozen_enum(self):
        v1 = {"input_tokens_1m", "output_tokens_1m", "cached_input_tokens_1m", "embedding_tokens_1m",
              "request", "gpu_hour", "cpu_hour", "storage_gb_month", "vector_gb_month", "agent_run",
              "seat_month", "license_month", "one_time"}
        self.assertEqual({k for k, m in self.reg.meters.items() if m["contract_status"] == "v1"}, v1)
        self.assertTrue({"egress_internet_gb", "egress_inter_region_gb"} <= set(self.reg.meters))

    def test_problem_detection(self):
        self.reg.licenses["LicenseRef-x"] = dict(self.reg.licenses["MIT"], kind="spdx_listed")
        self.reg.currencies["usd"] = dict(self.reg.currencies["USD"])
        probs = "\n".join(self.reg.problems())
        self.assertIn("kind/prefix mismatch", probs)
        self.assertIn("not ISO alpha-3", probs)
        self.assertIn("duplicate numeric code", probs)


class MigrationTests(unittest.TestCase):
    def test_up_seed_backfill_down(self):
        con = db(*UP)
        self.assertEqual(con.execute("PRAGMA foreign_key_check").fetchall(), [])
        counts = {t: con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in TABLES}
        self.assertEqual(counts["organization"], 12)
        self.assertEqual(counts["currency"], 13)
        self.assertEqual(counts["rate_meter"], 15)
        self.assertGreater(counts["catalog_license_assertion"], 50)
        # Every resolved legacy mapping points at an existing registry row.
        target = {"organization": ("organization", "id"), "region": ("region", "id"),
                  "currency": ("currency", "code"), "rate_meter": ("rate_meter", "id"),
                  "license": ("license_expression", "id")}
        for reg, (table, col) in target.items():
            dangling = con.execute(
                f"SELECT raw_value FROM legacy_value_mapping m WHERE registry = ? AND resolved_id IS NOT NULL "
                f"AND NOT EXISTS (SELECT 1 FROM {table} t WHERE t.{col} = m.resolved_id)", (reg,)).fetchall()
            self.assertEqual(dangling, [], reg)
        # Region strings are only identities together with their scope.
        rows = con.execute("SELECT DISTINCT scope_key, resolved_id FROM legacy_value_mapping "
                           "WHERE registry='region' AND raw_value='us-east-1'").fetchall()
        self.assertEqual(rows, [("org.amazon-web-services", "region.amazon-web-services.us-east-1")])
        con.executescript((MIG / "0001_registries.down.sql").read_text(encoding="utf-8"))
        left = con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        self.assertEqual(left, [])

    def test_constraints_reject_bad_rows(self):
        con = db(*UP[:2])
        bad = [
            "INSERT INTO currency VALUES ('usd','001',2,'x','active',NULL)",
            "INSERT INTO currency VALUES ('ZZZ','002',2,'x','historic',NULL)",
            "INSERT INTO region (id, scope_organization_id, provider_code, region_kind, status, source_uri) "
            "VALUES ('r.dup','org.amazon-web-services','us-east-1','provider_region','active','u')",
            "INSERT INTO region (id, scope_organization_id, provider_code, region_kind, status, source_uri) "
            "VALUES ('r.noorg','org.missing','x','provider_region','active','u')",
            "INSERT INTO license VALUES ('LicenseRef-x','x','spdx_listed','license','u',NULL)",
            "INSERT INTO license VALUES ('LicenseRef-y','y','license_ref','service_terms','u',NULL)",
            "INSERT INTO rate_meter VALUES ('egress_x','data_transfer','GB','vnext_proposed',NULL,NULL,'d')",
            "INSERT INTO catalog_license_assertion VALUES ('i','1','license.spdx_id','known',NULL,'MIT',NULL,NULL)",
            "INSERT INTO catalog_license_assertion VALUES ('i','1','license.spdx_id','unknown',NULL,NULL,NULL,NULL)",
            "INSERT INTO legacy_value_mapping VALUES ('currency','currency','USD','','resolved',NULL,'r')",
            "INSERT INTO legacy_value_mapping VALUES ('currency','currency','ABC','','unrecognized','ABC','r')",
            "INSERT INTO organization (id, display_name, status, source_uri) VALUES ('org.x','X','merged','u')",
            "INSERT INTO organization_alias VALUES ('display_name','NVIDIA','nvidia','org.missing')",
        ]
        for sql in bad:
            with self.subTest(sql=sql[:70]):
                with self.assertRaises(sqlite3.IntegrityError):
                    con.execute(sql)
        con.execute("INSERT INTO legacy_value_mapping VALUES "
                    "('currency','currency','ABC','','unrecognized',NULL,'not in registry')")

    def test_ddl_avoids_postgres_only_syntax(self):
        """Keeps 0001 portable so this offline SQLite test exercises the same text."""
        lines = (MIG / "0001_registries.up.sql").read_text(encoding="utf-8").lower().splitlines()
        code = "\n".join(l for l in lines if not l.strip().startswith("--"))
        for token in ("jsonb", "serial", "identity", "::", " ~ ", "create schema", "ai_builder."):
            self.assertNotIn(token, code)


class ClassifierTests(unittest.TestCase):
    def setUp(self):
        self.reg = rg.Registry()

    def res(self, fn, raw, *a, **k):
        r = fn(self.reg, raw, *a, **k)
        return r["resolution"], r["resolved_id"]

    def test_currency(self):
        c = rg.classify_currency
        self.assertEqual(self.res(c, "USD"), ("resolved", "USD"))
        self.assertEqual(self.res(c, "usd"), ("invalid", None))
        self.assertEqual(self.res(c, "US"), ("invalid", None))
        self.assertEqual(self.res(c, 840), ("invalid", None))
        self.assertEqual(self.res(c, "ABC"), ("unrecognized", None))
        self.assertEqual(self.res(c, "DEM"), ("historic", "DEM"))
        self.assertEqual(self.res(c, "XXX"), ("special_code", "XXX"))

    def test_meter(self):
        m = rg.classify_meter
        self.assertEqual(self.res(m, "gpu_hour"), ("resolved", "gpu_hour"))
        self.assertEqual(self.res(m, "egress_internet_gb"), ("vnext_only", "egress_internet_gb"))
        self.assertEqual(self.res(m, "egress_gb"), ("unrecognized", None))
        self.assertEqual(self.res(m, ""), ("invalid", None))

    def test_organization(self):
        o = rg.classify_org
        self.assertEqual(self.res(o, "NVIDIA"), ("resolved_alias", "org.nvidia"))
        r = o(self.reg, "nvidia")
        self.assertEqual((r["resolution"], r["resolved_id"]), ("resolved_alias", "org.nvidia"))
        self.assertIn("case-insensitive", r["reason"])
        self.assertEqual(self.res(o, "AMD"), ("unrecognized", None))
        self.assertEqual(self.res(o, "Fixture Hardware Inc.", fixture=True), ("fictional_fixture", None))
        self.assertEqual(self.res(o, "  "), ("invalid", None))

    def test_license(self):
        L = rg.classify_license
        self.assertEqual(self.res(L, "MIT"), ("resolved", "MIT"))
        self.assertEqual(self.res(L, "mit"), ("resolved_alias", "MIT"))
        self.assertEqual(self.res(L, "Apache-2.0 OR MIT"), ("resolved", "Apache-2.0 OR MIT"))
        self.assertEqual(self.res(L, "(apache-2.0 AND MIT)"), ("resolved_alias", "(Apache-2.0 AND MIT)"))
        self.assertEqual(self.res(L, "MIT and Apache-2.0"), ("invalid", None))
        self.assertEqual(self.res(L, "MIT OR"), ("invalid", None))
        self.assertEqual(self.res(L, "(MIT"), ("invalid", None))
        self.assertEqual(self.res(L, "GPL-3.0-only"), ("unrecognized", None))
        self.assertEqual(self.res(L, "NOASSERTION"), ("unknown", None))
        self.assertEqual(self.res(L, "NONE"), ("unknown", None))
        self.assertEqual(self.res(L, "https://openai.com/policies/services-agreement"),
                         ("resolved_alias", "LicenseRef-pya-openai-services-agreement"))
        self.assertEqual(self.res(L, "https://example.com/terms"), ("unrecognized", None))
        self.assertEqual(self.res(L, "TEST-ONLY", fixture=True), ("fictional_fixture", None))

    def test_spdx_parser_terms(self):
        terms, err = rg.parse_spdx("GPL-2.0-or-later WITH Classpath-exception-2.0 OR MIT+")
        self.assertIsNone(err)
        self.assertEqual(terms, [("GPL-2.0-or-later", False, "Classpath-exception-2.0"), ("MIT", True, None)])

    def test_region(self):
        g = rg.classify_region
        aws = "org.amazon-web-services"
        self.assertEqual(self.res(g, "us-east-1", aws), ("resolved", "region.amazon-web-services.us-east-1"))
        self.assertEqual(self.res(g, "us-ks-2", "org.runpod"), ("resolved_alias", "region.runpod.us-ks-2"))
        self.assertEqual(self.res(g, "us-east-1", None), ("unscoped", None))
        self.assertEqual(self.res(g, "us-east-1", "org.modal"), ("unrecognized", None))
        self.assertEqual(self.res(g, "us-east-fixture", None, fixture=True), ("fictional_fixture", None))

    def test_scope_prefers_infrastructure_host(self):
        self.assertEqual(self.reg.scope_org("huggingface-endpoints-aws"), "org.amazon-web-services")
        self.assertEqual(self.reg.scope_org("runpod-pods"), "org.runpod")
        self.assertIsNone(self.reg.scope_org("nvidia-l40s"))


class CrosswalkTests(unittest.TestCase):
    def test_synthetic_legacy_tree(self):
        """Unknown and legacy values each get their own resolution."""
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp, "pricing/proposals")
            p.mkdir(parents=True)
            (p / "legacy.json").write_text(json.dumps({"rates": [
                {"id": "a", "catalog_item_id": "unlinked-item", "meter": "egress_internet_gb",
                 "region": "us-east-1", "unit_price": {"amount": "0", "currency": "DEM"},
                 "conditions": ["Internet egress billed separately."]},
                {"id": "b", "catalog_item_id": "aws-ec2", "meter": "bandwidth",
                 "region": "us-east-1", "unit_price": {"amount": "1", "currency": "usd"}},
            ]}))
            c = Path(tmp, "catalog/proposals")
            c.mkdir(parents=True)
            (c / "item.json").write_text(json.dumps({
                "id": "x-item", "kind": "accelerator", "version": "1", "license": {"spdx_id": "NOASSERTION"},
                "spec": {"vendor": "Example Vendor", "license_ref": "MIT OR GPL-3.0-only"}}))
            (c / "broken.json").write_text("{")
            docs = list(rg.dir_source(tmp, rg.DEFAULT_PATHS))
            out = rg.crosswalk(rg.Registry(), docs, {"repository": "synthetic", "rev": None})
        got = {(r["file"].split("/")[-1], r["json_path"]): r["resolution"] for r in out["rows"]}
        self.assertEqual(got, {
            ("broken.json", "$"): "invalid",
            ("item.json", "$.license.spdx_id"): "unknown",
            ("item.json", "$.spec.license_ref"): "unrecognized",
            ("item.json", "$.spec.vendor"): "unrecognized",
            ("legacy.json", "$.rates[0].meter"): "vnext_only",
            ("legacy.json", "$.rates[0].region"): "unscoped",
            ("legacy.json", "$.rates[0].unit_price.currency"): "historic",
            ("legacy.json", "$.rates[1].meter"): "unrecognized",
            ("legacy.json", "$.rates[1].region"): "resolved",
            ("legacy.json", "$.rates[1].unit_price.currency"): "invalid",
        })
        self.assertEqual([e["rate_id"] for e in out["transfer_coverage"]], ["a"])
        # Item with a license field present is not counted as "no assertion".
        self.assertEqual(out["license_no_assertion_by_kind"], {})

    def test_checked_in_report_shape(self):
        d = json.loads(CHECK.read_text(encoding="utf-8"))
        self.assertEqual(d["source"]["rev"], PINNED)
        public = [r for r in d["rows"] if not r["file"].startswith("contracts/v1/examples/")]
        self.assertTrue(public)
        self.assertEqual({r["resolution"] for r in public}, {"resolved", "resolved_alias"})
        fixtures = {r["resolution"] for r in d["rows"] if r["file"].startswith("contracts/v1/examples/")}
        self.assertIn("fictional_fixture", fixtures)
        self.assertEqual({e["rate_id"] for e in d["transfer_coverage"]},
                         {"hf-aws-l4-replica-hour", "r2-standard-storage"})

    def test_reproducible_against_pinned_research_commit(self):
        root = os.environ.get("PYA_RESEARCH_ROOT") or str(BASE.parent.parent / "pick-your-ai-research")
        ok = subprocess.run(["git", "-C", root, "cat-file", "-e", PINNED + "^{commit}"],
                            capture_output=True).returncode == 0 if Path(root).exists() else False
        if not ok:
            self.skipTest(f"research commit {PINNED[:12]} not available; set PYA_RESEARCH_ROOT")
        docs = list(rg.git_source(root, PINNED, rg.DEFAULT_PATHS))
        meta = {"repository": "pick-your-ai-research", "rev": PINNED, "paths": list(rg.DEFAULT_PATHS)}
        fresh = json.dumps(rg.crosswalk(rg.Registry(), docs, meta), indent=1, ensure_ascii=False) + "\n"
        self.assertEqual(fresh, CHECK.read_text(encoding="utf-8"))


class VNextExampleTests(unittest.TestCase):
    def test_egress_example_uses_registered_meters_and_currencies(self):
        reg = rg.Registry()
        doc = json.loads((BASE / "vnext/examples/pricebook-egress.vnext.json").read_text(encoding="utf-8"))
        statuses = set()
        for rate in doc["rates"]:
            self.assertIn(rate["meter"], reg.meters)
            statuses.add(reg.meters[rate["meter"]]["contract_status"])
            self.assertEqual(rg.classify_currency(reg, rate["unit_price"]["currency"])["resolution"], "resolved")
        self.assertIn("vnext_proposed", statuses)  # v1 would reject this document


if __name__ == "__main__":
    unittest.main()
