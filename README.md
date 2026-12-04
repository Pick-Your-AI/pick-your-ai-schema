# Pick Your AI: Catalog Schema

The Postgres database design behind the Pick Your AI catalog: tables, migrations, ID rules and the decisions behind them.

**Lead maintainer:** Mark (@Mark-Saun)
**Team:** CompleteTech (@CompleteDotTech), oxferd (@oxfern), zwright (@zwright8), casualsmoker (@Mattycodes69)

## Scope

- **Here:** the database schema (DDL, migrations, seed and test data, ID and storage decisions). The proposed ID scheme and cross-repo crosswalk for #40 are in [`identity/`](identity/README.md).
- **Not here:** the shared data contract. JSON Schemas, the OpenAPI spec and component types stay in [pick-your-ai-research](https://github.com/Pick-Your-AI/pick-your-ai-research) (`contracts/v1`), and contract changes go through research #40. This repo builds on that contract.

## Open work

Tracked in internal-discussion: [#19 Data schema and database](https://github.com/Pick-Your-AI/internal-discussion/issues/19) and the gap issues it links (#40–#54), starting with:

- #40 Choose one ID scheme for every repo
- #41 Decide normalized tables vs. JSON snapshots
- #42 Add organization, license, region and currency entities
- #43 Split models into family, release and artifact
