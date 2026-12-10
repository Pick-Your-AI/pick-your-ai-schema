# Glossary

**Branded copies:** [PDF, Word and web page](https://github.com/Pick-Your-AI/Knowledge-Base/tree/main/documents/glossaries/schema)

Draft. No term here is frozen. The hand-back copy is `vocab/pick-your-ai-schema.yaml` in [Knowledge-Base](https://github.com/Pick-Your-AI/Knowledge-Base).

Basis: **defined** = this repository states the meaning; **named** = the word is used without a definition; **planned** = appears only in open work; **extracted** = read from a field or file name. Seed IDs carry the Knowledge-Base definition.

| Term | ID | Upper class | Definition | Basis | Source |
| --- | --- | --- | --- | --- | --- |
| database schema | `term.db.schema` | `upper.Document` | The Postgres design behind the Pick Your AI catalog: tables, migrations, ID rules and the decisions behind them. Distinct from a JSON Schema. | defined | `README.md:3` |
| migration | `term.db.migration` | `upper.Document` | A versioned change to the database schema, kept in this repo. The README names it in scope and gives no further definition. | named | `README.md:3` |
| seed and test data | `term.db.seed_data` | `upper.Document` | Data kept in this repo to populate or test the database. The README names it in scope and gives no further definition. | named | `README.md:10` |
| shared data contract | `term.contract.shared` | `upper.Document` | The JSON Schemas, OpenAPI spec and component types owned by pick-your-ai-research (contracts/v1). This repo builds on it and does not define it. | defined | `README.md:11` |
| ID scheme | `term.db.id_scheme` | `upper.Rule` | The single identifier scheme to be used by every repo. Still open in the schema work linked from the README. | planned | `README.md:17` |
| model family | `term.model.family` | `upper.Artifact` | A named line of models from one provider sharing architecture lineage (e.g. Qwen3). Has no weights or context window of its own. | planned | `README.md:20` |
| model release | `term.model.release` | `upper.Artifact` | One specific published model within a family, with fixed parameter count and context window (e.g. Qwen3-32B). Capabilities such as context window belong here. | planned | `README.md:20` |
| model artifact | `term.model.artifact` | `upper.Artifact` | A concrete downloadable file set of a release in one format and precision (e.g. Qwen3-32B Q4_K_M GGUF). Size and VRAM need are properties of the artifact, not the release. | planned | `README.md:20` |
| organization | `term.organization.vendor` | `upper.Agent` | Planned catalog entity for an organization. Named in the open work; fields and meaning are not defined yet. | planned | `README.md:19` |
| license | `term.license.terms` | `upper.Rule` | Planned catalog entity for a license. Named in the open work; not defined yet. | planned | `README.md:19` |
| region | `term.compute.region` | `upper.Scope` | Planned catalog entity for a region. Named in the open work; whether it means cloud region or legal jurisdiction is not decided. | planned | `README.md:19` |
| currency | `term.price.currency` | `upper.Identifier` | Planned catalog entity for a currency. Named in the open work; not defined yet. | planned | `README.md:19` |
