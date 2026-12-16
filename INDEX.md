# Vocabulary index

Where schema vocabulary is defined or proposed in this repository. This index points to sources; it does not define terms.

| Path | What it covers |
| --- | --- |
| [`README.md`](README.md) | Repo scope, the boundary with the shared contract, and the planned schema decisions (#40–#43 in the open work linked from the README). |
| [`GLOSSARY.md`](GLOSSARY.md) | Draft schema terms with their IDs, upper classes, basis and sources. No term is frozen. Names the Knowledge-Base hand-back copy. |
| [`docs/column-concept-provenance.md`](docs/column-concept-provenance.md) | Proposed mappings from SQL columns and scoped JSON members to draft concept IDs, with pinned sources and the decisions still open (#7). A proposal, not adopted DDL. |
| `.github/workflows/pullfrog.yml` | Agent runner configuration (provider key names, token limits). Not catalog vocabulary; no terms are taken from it. |

No DDL, migrations, seed data, enums or type definitions exist in this repo yet. Shared JSON Schemas, the OpenAPI spec and component types are defined in pick-your-ai-research contracts/v1, not here. Shared term IDs live in the [Knowledge-Base dictionary](https://github.com/Pick-Your-AI/Knowledge-Base/tree/main/dictionary).
