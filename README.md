<!-- showcase:banner:start -->
<p align="center">
  <img src="docs/images/banner.png" alt="pick-your-ai-schema by Pick Your AI" width="100%">
</p>
<!-- showcase:banner:end -->

<!-- showcase:nav:start -->
**Pick Your AI** · [All repositories](https://github.com/Pick-Your-AI) · [Docs](docs/) · [Contributing](https://github.com/Pick-Your-AI/.github/blob/main/CONTRIBUTING.md) · [Security](https://github.com/Pick-Your-AI/.github/blob/main/SECURITY.md)
<!-- showcase:nav:end -->

<div align="center">

# Pick Your AI: Catalog Schema

<!-- showcase:badges:start -->
![Type Workspace](https://img.shields.io/badge/type-Workspace-0F766E)
![License MIT](https://img.shields.io/badge/license-MIT-115E59)
<!-- showcase:badges:end -->

<!-- showcase:tagline:start -->
<!-- showcase:tagline:generated sha256=20cb780b6404be49321feea2c1c42b32d0c9598e5325a32b829ac69fb31882f1 -->
**Draft PostgreSQL schemas, migration plans, and field-to-concept provenance for the Pick Your AI catalog.**
<!-- showcase:tagline:end -->

</div>

---

## About

The PostgreSQL database design repository behind the Pick Your AI catalog: table structures, migration plans, identifier schemes, entity registries, and versioned field-to-concept provenance built on top of the shared data contract in [pick-your-ai-research](https://github.com/Pick-Your-AI/pick-your-ai-research) (`contracts/v1`).

**Lead maintainer:** `@Mark-Saun`
**Team:** `@CompleteDotTech`, `@oxfern`, `@zwright8`, `@Mattycodes69`

> [!NOTE]
> **Design phase:** No SQL DDL, migrations, or seed data have landed on `main` yet (see [INDEX.md](INDEX.md) and [ROADMAP.md](ROADMAP.md)). Today `main` holds the schema design scope, vocabulary foundation, and the field-to-concept provenance proposal ([docs/column-concept-provenance.md](docs/column-concept-provenance.md)); concrete SQL proposals are under review in open pull requests.

## Install

This repository currently contains Markdown design and vocabulary documents only (no build or runtime dependencies):

```bash
git clone https://github.com/Pick-Your-AI/pick-your-ai-schema.git
cd pick-your-ai-schema
```

## Quick Start

Start with the repository index and active design documents:

1. Read [INDEX.md](INDEX.md) for the verified inventory of files and scope boundaries on `main`.
2. Review [docs/column-concept-provenance.md](docs/column-concept-provenance.md) for the proposed versioned bindings from SQL columns (`sql_column`) and scoped JSON snapshot members (`json_member`) to shared `Knowledge-Base` concept IDs.
3. Check [ROADMAP.md](ROADMAP.md) and [GLOSSARY.md](GLOSSARY.md) for planned schema decisions and draft terms.

## Usage

### Repository Layout

| Path | Contents |
| --- | --- |
| [docs/column-concept-provenance.md](docs/column-concept-provenance.md) | Proposal for versioned field-to-concept provenance (`#7`), with pinned SQL/JSON examples, explicit unit bindings, and deprecation guardrails |
| [INDEX.md](INDEX.md) | Verified inventory of schema documentation and boundary with `contracts/v1` |
| [GLOSSARY.md](GLOSSARY.md) | Draft schema terms mapped to upper-ontology classes and pinned `Knowledge-Base` definitions |
| [ROADMAP.md](ROADMAP.md) | Planned schema design milestones (with branded copies linked in `pick-your-ai-knowledge-base`) |
| [llms.txt](llms.txt) & [AGENTS.md](AGENTS.md) | Static AI-reader entry point, untrusted-data boundary, escalation route, and Pick Your AI brand guidelines |

### Planned Schema Decisions

Tracked in [ROADMAP.md](ROADMAP.md) and open repository issues/PRs:

- Choose a single identifier scheme across Pick Your AI catalog repositories.
- Decide between normalized relational tables and versioned JSON snapshots (or a hybrid representation).
- Model organization, license, region, currency, and rate-meter registries.
- Split models cleanly into family, release, and artifact entities.
- Bind SQL columns and JSON members to pinned `Knowledge-Base` glossary revisions without automatic deprecation chasing ([docs/column-concept-provenance.md](docs/column-concept-provenance.md)).

## Development

CI runs `.github/workflows/brand-check.yml` (`Pick-Your-AI/pick-your-ai-brand-kit` reusable `brand-check` workflow in `warn` mode; `.brand-check.yml` enforces the `AGENTS.md` brand section). Follow [AGENTS.md](AGENTS.md) for escalation routes and untrusted-text rules before proposing schema changes.

## Notes

### Scope and Companion Repositories

- **Here:** PostgreSQL schema design (DDL, migrations, seed and test data, identifier and storage decisions, field-to-concept provenance).
- **Not here:** the shared data contract (JSON Schemas, OpenAPI spec, and canonical component types live in [pick-your-ai-research](https://github.com/Pick-Your-AI/pick-your-ai-research) `contracts/v1`, with contract changes routed through research `#40`), hardware catalog records ([pick-your-ai-hardware](https://github.com/Pick-Your-AI/pick-your-ai-hardware)), verification checks ([pick-your-ai-data-quality](https://github.com/Pick-Your-AI/pick-your-ai-data-quality)), and shared dictionary terms ([pick-your-ai-knowledge-base](https://github.com/Pick-Your-AI/pick-your-ai-knowledge-base)).

## License

MIT License. See [LICENSE](LICENSE).
