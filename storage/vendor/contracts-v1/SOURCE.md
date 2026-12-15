# Vendored frozen contract inputs (read-only)

These files are byte-for-byte copies of `contracts/v1/` from
[pick-your-ai-research](https://github.com/Pick-Your-AI/pick-your-ai-research)
(`ai-builder-contract-v1`, version `1.0.0`). They are test inputs for the
storage draft in this directory. They are not a fork and must not be edited
here. Contract changes go through research #40.

- Upstream tree: `contracts/v1` as last changed by research commit
  `9769fcd9ea380b1211669b2753181c7782444178` (the adopted 1.0.0 import), read
  at research `main` `01608126652bd67bafd61763039a2e2d9ffaf8e1`.
- `IMPORT_MANIFEST.json` is the upstream manifest. `storage/tests/test_static.py`
  checks that every vendored file matches the SHA-256 recorded there.
- License: MIT, copyright Pick Your AI contributors (see `LICENSE` here).

| Path | Why it is vendored |
| --- | --- |
| `sql/postgres_reference.sql` | Publication target. The draft writes snapshots into these unchanged tables. |
| `examples/catalog.json`, `pricebook.json`, `ruleset.json`, `dependency-graph.json` | Round-trip fixtures (fictional). |
| `schemas/*.schema.json` | Static checks that the draft DDL vocabularies match the v1 enums. |
