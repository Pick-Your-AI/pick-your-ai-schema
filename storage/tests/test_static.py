"""Static checks that need no database: vendored v1 bytes match the upstream
manifest, and the draft DDL vocabularies match the frozen v1 enums."""

from __future__ import annotations

import hashlib
import json
import re
import unittest
from pathlib import Path

STORAGE = Path(__file__).resolve().parents[1]
V1 = STORAGE / "vendor" / "contracts-v1"
SQL = {p.name: p.read_text(encoding="utf-8") for p in (STORAGE / "sql").glob("*.sql")}
ALL_SQL = "\n".join(SQL.values())


def schema(name: str) -> dict:
    return json.loads((V1 / "schemas" / name).read_text(encoding="utf-8"))


def check_list(column: str) -> set[str]:
    """Values of the first `column IN (...)` CHECK list in the draft DDL."""
    match = re.search(rf"\b{column}\s+IN\s*\(([^)]*)\)", ALL_SQL)
    if not match:
        raise AssertionError(f"no CHECK list for {column}")
    return set(re.findall(r"'([^']*)'", match.group(1)))


class VendoredContractTest(unittest.TestCase):
    def test_vendored_files_match_import_manifest(self):
        manifest = json.loads((V1 / "IMPORT_MANIFEST.json").read_text(encoding="utf-8"))
        expected = {f["path"]: f["sha256"] for f in manifest["files"]}
        vendored = [p for p in V1.rglob("*")
                    if p.is_file() and p.name not in {"IMPORT_MANIFEST.json", "SOURCE.md", "LICENSE"}]
        self.assertEqual(len(vendored), 11)
        for path in vendored:
            rel = path.relative_to(V1).as_posix()
            with self.subTest(path=rel):
                self.assertIn(rel, expected)
                self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), expected[rel])

    def test_draft_never_alters_ai_builder_objects(self):
        for name, text in SQL.items():
            with self.subTest(file=name):
                self.assertIsNone(
                    re.search(r"\b(ALTER|DROP|CREATE)\s+(TABLE|INDEX|VIEW)\s+(IF\s+(NOT\s+)?EXISTS\s+)?ai_builder\.", text, re.I)
                    or re.search(r"\bCREATE\s+(TRIGGER|INDEX|RULE|POLICY)\b[^;]*?\bON\s+ai_builder\.", text, re.I),
                    "draft must not create/alter objects in ai_builder")
                self.assertIsNone(re.search(r"\b(UPDATE|DELETE\s+FROM|TRUNCATE)\s+ai_builder\.", text, re.I))


class VocabularyTest(unittest.TestCase):
    def setUp(self):
        self.item = schema("catalog-item.schema.json")["properties"]
        self.common = schema("common.schema.json")["$defs"]

    def test_kind_registry_seed_matches_v1_enum(self):
        seed = re.search(r"unnest\(ARRAY\[(.*?)\]\)", SQL["010_registries.sql"], re.S).group(1)
        self.assertEqual(set(re.findall(r"'([a-z_]+)'", seed)), set(self.item["kind"]["enum"]))

    def test_item_enums(self):
        for column in ("tier", "status", "billing_class"):
            with self.subTest(column=column):
                self.assertEqual(check_list(column), set(self.item[column]["enum"]))
        self.assertEqual(check_list("verification_status"),
                         set(self.common["provenance"]["properties"]["verification_status"]["enum"]))

    def test_rate_rule_edge_enums(self):
        rate = schema("pricebook.schema.json")["properties"]["rates"]["items"]["properties"]
        rule = schema("ruleset.schema.json")["properties"]["rules"]["items"]["properties"]
        edge = schema("dependency-graph.schema.json")["properties"]["edges"]["items"]["properties"]
        pairs = {
            "meter": rate["meter"], "price_type": rate["price_type"],
            "severity": rule["severity"], "on_unknown": rule["on_unknown"],
            "relationship": edge["relationship"], "activation": edge["activation"],
        }
        for column, spec in pairs.items():
            with self.subTest(column=column):
                self.assertEqual(check_list(column), set(spec["enum"]))

    def test_id_and_decimal_patterns_match_v1(self):
        id_pattern = self.common["id"]["pattern"]
        self.assertIn(f"~ '{id_pattern}'", ALL_SQL)
        self.assertIn(f"~ '{self.common['decimal']['pattern']}'", ALL_SQL)
        self.assertIn(f"~ '{self.common['currency']['pattern']}'", ALL_SQL)

    def test_v1_top_level_item_fields_are_all_projected(self):
        projection = re.search(r"FUNCTION catalog_store\.project_v1_item.*?\$\$(.*?)\$\$",
                               SQL["040_publication.sql"], re.S).group(1)
        for field in self.item:
            with self.subTest(field=field):
                self.assertIn(f"'{field}'", projection)


if __name__ == "__main__":
    unittest.main()
