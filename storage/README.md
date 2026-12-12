# Catalog storage draft (#41)

A proposed, not adopted, answer to "normalized tables vs. JSON snapshots". The
recommendation, alternatives, publication semantics, migration impact and open
decisions are in [DECISION.md](DECISION.md).

| Path | Contents |
| --- | --- |
| `sql/010_registries.sql` | Schema `catalog_store`, contract and kind registries, sources, link types, shared helpers and guards |
| `sql/020_items.sql` | Items, item versions, evidence, item links |
| `sql/030_rates_rules_edges.sql` | Price rates, rules, dependency edges |
| `sql/040_publication.sql` | Publication records, wire artifacts, v1 projections, publish/import/adopt/verify functions |
| `sql/090_roles.sql` | Optional least-privilege placeholder roles |
| `examples/publish_walkthrough.sql` | Author, query, publish, revise, republish, read back (fictional data); captured output in `.out` |
| `tests/` | Static checks (no database) and live smoke tests against a throwaway cluster |
| `vendor/contracts-v1/` | Byte-for-byte copies of frozen v1 inputs, checksum-verified ([SOURCE.md](vendor/contracts-v1/SOURCE.md)) |

## Apply

Requires PostgreSQL 15 or later. The v1 reference DDL must be loaded first:

```sh
psql -v ON_ERROR_STOP=1 -f storage/vendor/contracts-v1/sql/postgres_reference.sql
for f in storage/sql/0[1-4]*.sql; do psql -v ON_ERROR_STOP=1 -f "$f"; done
psql -v ON_ERROR_STOP=1 -f storage/sql/090_roles.sql   # optional
```

## Test

The tests use only the Python 3 standard library plus PostgreSQL's `initdb`,
`pg_ctl` and `psql`. Each run creates a temporary cluster that listens only on
a Unix socket inside its own temporary directory, and removes it afterwards.

```sh
PG_BIN=/path/to/postgresql/bin STORAGE_REQUIRE_PG=1 \
  python3 -m unittest discover -s storage/tests -v
```

If `PG_BIN` isn't set, binaries are looked up on `PATH`. If none are found, the
live tests skip, unless `STORAGE_REQUIRE_PG=1` is set, in which case they fail.
The static tests always run.
