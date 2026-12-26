"""Apply the registry migrations to a throwaway PostgreSQL cluster.

Skipped unless PYA_PG_BIN names a directory holding initdb, pg_ctl and psql.
The cluster lives in a temporary directory, listens only on a Unix socket in
that directory, and is stopped and deleted afterwards.

Set PYA_CATALOG_STORE_SQL to a directory containing the #41 draft
(010_registries.sql, 020_items.sql, 030_rates_rules_edges.sql) to also test
the optional binding in migrations/optional. Those files are only read.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
MIG = BASE / "migrations"
PG_BIN = os.environ.get("PYA_PG_BIN")
STORE = os.environ.get("PYA_CATALOG_STORE_SQL")
UP = ["0001_registries.up.sql", "0002_seed.sql", "0003_backfill_research_016081266526.sql"]


@unittest.skipUnless(PG_BIN and Path(PG_BIN, "initdb").exists(), "PYA_PG_BIN not set")
class PostgresTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="pya-reg-pg-")
        data, cls.sock = Path(cls.tmp, "data"), Path(cls.tmp)
        run = lambda *a: subprocess.run(a, check=True, capture_output=True, text=True)  # noqa: E731
        run(f"{PG_BIN}/initdb", "-D", str(data), "-U", "postgres", "-A", "trust", "--no-sync")
        run(f"{PG_BIN}/pg_ctl", "-D", str(data), "-w", "-l", str(Path(cls.tmp, "log")),
            "-o", f"-c listen_addresses='' -k {cls.sock} -c fsync=off", "start")

    @classmethod
    def tearDownClass(cls):
        subprocess.run([f"{PG_BIN}/pg_ctl", "-D", str(Path(cls.tmp, "data")), "-m", "immediate", "stop"],
                       capture_output=True)
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def psql(self, db, sql=None, file=None, ok=True):
        cmd = [f"{PG_BIN}/psql", "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1",
               "-h", str(self.sock), "-U", "postgres", "-d", db]
        cmd += ["-f", str(file)] if file else ["-c", sql]
        p = subprocess.run(cmd, capture_output=True, text=True)
        if ok and p.returncode:
            self.fail(f"psql failed: {p.stderr}")
        return p

    def fresh_db(self, name):
        self.psql("postgres", f"DROP DATABASE IF EXISTS {name}")
        self.psql("postgres", f"CREATE DATABASE {name}")
        self.psql(name, "CREATE SCHEMA pya_registry")
        self.psql(name, "ALTER DATABASE %s SET search_path = pya_registry" % name)

    def apply(self, db, files):
        for f in files:
            self.psql(db, file=MIG / f)

    def test_up_seed_backfill_constraints_down(self):
        self.fresh_db("reg")
        self.apply("reg", UP)
        counts = self.psql("reg", "SELECT (SELECT count(*) FROM organization), (SELECT count(*) FROM currency), "
                                  "(SELECT count(*) FROM rate_meter), (SELECT count(*) FROM legacy_value_mapping)"
                           ).stdout.strip()
        self.assertTrue(counts.startswith("12|13|15|"), counts)
        for sql in [
            "INSERT INTO currency VALUES ('usd','001',2,'x','active',NULL)",
            "INSERT INTO region (id, scope_organization_id, provider_code, region_kind, status, source_uri) "
            "VALUES ('r.dup','org.amazon-web-services','us-east-1','provider_region','active','u')",
            "INSERT INTO license VALUES ('LicenseRef-x','x','spdx_listed','license','u',NULL)",
            "INSERT INTO rate_meter VALUES ('egress_x','data_transfer','GB','vnext_proposed',NULL,NULL,'d')",
            "INSERT INTO catalog_license_assertion VALUES ('i','1','license.spdx_id','known',NULL,'MIT',NULL,NULL)",
            "INSERT INTO legacy_value_mapping VALUES ('currency','currency','USD','x','resolved',NULL,'r')",
        ]:
            with self.subTest(sql=sql[:60]):
                p = self.psql("reg", sql, ok=False)
                self.assertNotEqual(p.returncode, 0)
                self.assertRegex(p.stderr, r"violates (check|foreign key|unique) constraint")
        self.apply("reg", ["0001_registries.down.sql"])
        left = self.psql("reg", "SELECT count(*) FROM pg_tables WHERE schemaname = 'pya_registry'").stdout.strip()
        self.assertEqual(left, "0")
        self.apply("reg", UP)  # re-runnable after down

    @unittest.skipUnless(STORE and Path(STORE or ".", "020_items.sql").exists(), "PYA_CATALOG_STORE_SQL not set")
    def test_optional_catalog_store_binding(self):
        self.fresh_db("bound")
        for f in ("010_registries.sql", "020_items.sql", "030_rates_rules_edges.sql"):
            self.psql("bound", file=Path(STORE, f))
        self.apply("bound", UP)
        # One stored item version that matches a backfilled license assertion,
        # one AWS compute item with a rate carrying a region code.
        self.psql("bound", """
            INSERT INTO catalog_store.items (id, kind) VALUES
              ('agent_framework.crewai', 'agent_framework'),
              ('aws-ec2-g6e-xlarge-us-east-1', 'compute_profile');
            INSERT INTO catalog_store.item_versions (item_id, version, tier, name, status, billing_class, spec, updated_at)
            VALUES ('agent_framework.crewai', '1.15.28', 'T4', 'CrewAI', 'active', 'free', '{}', now()),
                   ('aws-ec2-g6e-xlarge-us-east-1', '2026-10-16', 'T2', 'g6e', 'active', 'metered', '{}', now());
            INSERT INTO catalog_store.price_rates (id, rate_revision, catalog_item_id, catalog_item_version, meter,
                region, amount, currency, valid_from, provenance_checked_at, provenance_verification_status, price_type)
            VALUES ('rate.a', 1, 'aws-ec2-g6e-xlarge-us-east-1', '2026-10-16', 'gpu_hour', 'us-east-1', '1.0', 'USD',
                    now(), now(), 'unverified', 'list'),
                   ('rate.b', 1, 'aws-ec2-g6e-xlarge-us-east-1', '2026-10-16', 'gpu_hour', NULL, '1.0', 'XXX',
                    now(), now(), 'unverified', 'list');
        """)
        self.apply("bound", ["optional/0101_bind_catalog_store.up.sql"])
        unbound = int(self.psql("bound", "SELECT count(*) FROM unbound_catalog_refs").stdout)
        self.assertGreater(unbound, 0)  # backfilled rows awaiting their item versions
        bound = self.psql("bound", "SELECT count(*) FROM unbound_catalog_refs "
                                   "WHERE catalog_item_id = 'agent_framework.crewai'").stdout.strip()
        self.assertEqual(bound, "0")
        # New rows are bound immediately, by exact (item_id, version).
        p = self.psql("bound", "INSERT INTO catalog_license_assertion VALUES ('agent_framework.crewai','9.9.9',"
                               "'spec.license_ref','unknown',NULL,NULL,'test',NULL)", ok=False)
        self.assertIn("catalog_license_assertion_item_version_fk", p.stderr)
        # VALIDATE refuses while unbound rows remain.
        p = self.psql("bound", "ALTER TABLE catalog_license_assertion VALIDATE CONSTRAINT "
                               "catalog_license_assertion_item_version_fk", ok=False)
        self.assertNotEqual(p.returncode, 0)
        res = self.psql("bound", "SELECT rate_id, meter_status, currency_status, region_id, region_resolution "
                                 "FROM price_rate_resolution ORDER BY rate_id").stdout.strip().splitlines()
        self.assertEqual(res, ["rate.a|v1|active|region.amazon-web-services.us-east-1|resolved",
                               "rate.b|v1|special||absent"])
        self.apply("bound", ["optional/0101_bind_catalog_store.down.sql", "0001_registries.down.sql"])


if __name__ == "__main__":
    unittest.main()
