# Catalog storage: normalized tables with immutable published snapshots

| | |
| --- | --- |
| Issue | internal-discussion #41 (part of #19) |
| Status | **Proposed. Not adopted.** Needs review by the #41 lead and the receiving service owner. Contract changes go through research #40. |
| Recommendation | Option C: normalized authoring tables, with immutable v1 snapshots published from them into the unchanged `ai_builder` tables |
| Draft DDL | [`sql/`](sql/), tested live by [`tests/`](tests/) |

## Context

- The frozen reference DDL (`contracts/v1/sql/postgres_reference.sql`, vendored
  in [`vendor/contracts-v1`](vendor/contracts-v1/SOURCE.md)) stores each catalog
  snapshot, pricebook, ruleset and dependency graph as one JSONB document. It
  has no table per item, so the catalog can't be searched, queried or edited
  item by item. Its header makes JSONB the transport-agnostic source of truth
  and requires snapshot ids to be globally stable and immutable.
  `build_revisions` has foreign keys to `catalog_snapshots(id)`,
  `dependency_graphs(id)`, `rulesets(id, version)` and `pricebooks(id)`.
- Pipeline **D-004** keeps one canonical planner API: TypeScript/Node with
  PostgreSQL on Render, placed in the website's `services/planner-api`. The
  pipeline delivers approved bytes and does not run a competing backend. So
  this storage design targets that one PostgreSQL database and adds no second
  service.
- Pipeline **D-008** (proposed) keeps a separately versioned multi-domain
  pipeline envelope and projects only compatible subsets into builder v1. The
  pipeline architecture asks for immutable releases built from exact approved
  record revisions, deterministic digests, and a channel pointer that is a
  separate versioned interface. Frozen v1 has no current-catalog endpoint.

## Options

| | A. JSONB snapshots only (status quo) | B. Normalized tables only | **C. Normalized + published snapshots** |
| --- | --- | --- | --- |
| Item-level search, edit, history | No: whole-document rewrite, GIN containment only | Yes | Yes |
| v1 documents and `build_revisions` FKs | Unchanged | Broken: snapshots must be assembled on read, and the FKs lose their target | Unchanged: same tables, same ids, same document shape |
| Immutability of published content | By convention plus grants | Hard: an edit changes every "snapshot" computed on read | Enforced: publication records and published rows are frozen by triggers |
| Reproducing exact served bytes | Only if bytes are kept elsewhere | No | Yes: wire bytes are stored once at publication |
| Cost | None now; editing doesn't scale | Contract and consumer rework | Extra tables, import/publish code, two representations to keep consistent |

**Recommendation: C.** Normalized rows are the authoring source of truth.
Published v1 documents are immutable outputs that are recorded with their exact
members. Saved builds keep pointing at the same `catalog_snapshots.id`
documents. The cost is keeping the two representations consistent. The draft
handles that with exact re-projection checks (`verify_v1_catalog_snapshot`,
`verify_wire_artifacts`) and import functions that refuse anything they can't
round-trip.

## What the draft contains

Schema `catalog_store`. It never creates or alters `ai_builder` objects
(checked statically). Load order: v1 DDL, then 010, 020, 030, 040, plus the
optional 090.

| "Done when" item | Draft table(s) |
| --- | --- |
| Items | `items` (stable id, immutable kind) |
| Item versions | `item_versions` (v1 top-level fields; kind-specific `spec` stays JSONB with a GIN index) |
| Organizations | Not duplicated here. Owned by #42 (`pya_registry`); see extension points |
| Sources / evidence | `sources` registry (optional link); `evidence` (v1 provenance, one ordered row per entry) |
| Registries | `contract_versions`, `kind_registry` (29 v1 kinds), `link_types` |
| Price rates | `price_rates` (logical id plus revision; exact decimal string plus a derived numeric column) |
| Rules | `rules` with `rule_affected_kinds` (one row per kind, FK to the kind registry) |
| Dependency edges | `dependency_edges` (kind level, v1 graph); `item_links` (typed item-to-item edges, vNext only) |
| Snapshot publication | `snapshot_publications`/`members`, `pricebook_*`, `ruleset_*`, `graph_*`, `wire_artifacts` |

Rates, rules and edges have no version in v1, so storage adds a positive
revision per logical id. A changed rate is a new revision. An identical
re-import reuses the existing revision.

## Publication semantics

1. `publish_v1_catalog_snapshot(id, revision, captured_at, members)` takes an
   ordered list of exact `{id, version}` members. It refuses empty lists,
   duplicate items, unknown versions, items without provenance, and kinds
   outside v1. It builds the v1 document from the rows, inserts it into
   `ai_builder.catalog_snapshots`, records the members, and stores the wire
   bytes. Pricebooks, rulesets and graphs work the same way. A pricebook can
   be bound to a published snapshot, and every rate must then reference a
   member of that snapshot.
2. **Immutable.** Publication records, members and wire artifacts refuse
   UPDATE, DELETE and TRUNCATE. Once a row is published, edits to the item
   version, its evidence and links, or to a rate, rule or edge, are refused
   with a hint to create a new version. Unpublished drafts stay editable.
3. **Idempotent under one id.** Publishing identical content under an existing
   id returns `created: false` with the stored digests. Different content
   under an existing id is refused, so ids are never reused.
4. **Concurrency.** Publishers take an exclusive transaction advisory lock.
   Guarded edits take the shared form before checking publication state. An
   edit that races an in-flight publish waits, then sees the publish and is
   refused (tested with two live sessions; the test fails if the lock is
   removed). Publishing requires READ COMMITTED and refuses other isolation
   levels. Trade-off: a long editing transaction delays publishing.
5. **Readback.** `verify_v1_catalog_snapshot` rebuilds a snapshot from its
   recorded members and compares it with the stored body.
   `verify_wire_artifacts` recomputes byte digests and checks JSON equality
   with the stored body.

### Digests and exact bytes

`ai_builder` stores `jsonb`, which drops whitespace, reorders keys and keeps
only the last duplicate key. The draft therefore never treats a digest of
`jsonb` text as the digest of bytes someone received:

| Field | Meaning |
| --- | --- |
| `body_jsonb_sha256` | SHA-256 of the UTF-8 text of the stored `jsonb` body. A database-internal consistency check, valid only within one PostgreSQL text-output behaviour. |
| `wire_sha256` (origin `generated`) | SHA-256 of bytes generated **once at publication** and stored in `wire_artifacts.wire_bytes`. These bytes are what is served. They are never regenerated. At publication they equal the UTF-8 of `jsonb::text`, so the two values coincide when first written, but only the stored bytes are authoritative afterwards. |
| `received_wire_sha256` (origin `received`) | SHA-256 of original artifact bytes supplied when adopting an existing snapshot. Kept verbatim, with whitespace and key order intact. |

`wire_artifact(kind, id, version)` returns the received bytes when they exist,
otherwise the generated bytes. Both kinds of bytes must decode to JSON equal to
the stored body, and each origin is recorded once per document.

### How existing snapshot bytes and digests are preserved

- Existing `ai_builder.catalog_snapshots` rows are **never rewritten**. The
  draft only inserts. `adopt_v1_catalog_snapshot(id, received_bytes,
  expected_wire_sha256)` imports the stored body into authoring rows and
  records the members, `body_jsonb_sha256` and a generated artifact. It then
  verifies an exact re-projection. A test checks that the row's `xmin` and
  text stay unchanged.
- If the original artifact bytes are available, they are passed in as
  `received_bytes`, optionally checked against a previously recorded digest,
  and stored verbatim. The regression test adopts the vendored
  `examples/catalog.json` bytes under the upstream manifest digest
  `2e9120db…fbf8`, against a row stored from a different (compact, sorted)
  encoding. The served bytes and digest are the original ones. The other
  encoding is refused as a replacement. Republishing the same content under
  the same id is a no-op.
- If original bytes are not available, no original-byte digest is claimed.
  Original whitespace and order are not reconstructed.
- If a stored body can't be reproduced exactly (for example a timestamp with a
  non-UTC offset), adoption is refused and the row stays a plain v1 snapshot.
- Adoption covers catalog snapshots only. Pricebooks, rulesets and graphs that
  existed before the draft can still be read but are not adopted yet.

## Value fidelity and stricter checks

- Timestamps are published as UTC with a trailing `Z`. Fractional seconds
  appear only when non-zero (trailing zeros removed) at PostgreSQL microsecond
  precision. Imports compare after the same normalization.
- Decimals keep their exact string (`"0.80"` stays `"0.80"`). Currency is
  `^[A-Z]{3}$`. There is no conversion or fallback.
- JSON numbers inside `spec`, `license`, `extensions` and rule expressions
  follow `jsonb` numeric semantics (for example `1e3` becomes `1000`).
- Stricter than v1: `valid_until > valid_from`; v1 publication refuses kinds
  registered for a later contract.
- The database does not run JSON Schema validation. As the v1 header
  requires, the application validates first. Import re-projects every member
  and aborts on any field it can't represent, instead of dropping it.

## Migration impact

- **Frozen contract v1:** no change. The v1 DDL, schemas, examples and API are
  untouched. Published documents use the same tables, ids and shape, and the
  round-trip tests compare them with all four v1 examples.
- **Existing data:** stays valid as plain v1 rows. It can be adopted one
  snapshot at a time without rewriting.
- **Service (#54, website `services/planner-api`):** a "current catalog"
  pointer or activation channel is a separate, mutable, versioned interface.
  It points at immutable publications and is not part of them. Publication
  and import don't depend on it. Storage ids are the v1 document ids;
  revision numbers and table keys aren't exposed as API identifiers, so ids
  stay opaque to API callers.
- **Pipeline (D-008):** pipeline releases would be imported into the authoring
  tables and published as v1 projections. Unsupported kinds stay withheld.

## Extension points (coordination)

- **#42 registries (`pya_registry`).** The organization, license, region,
  currency and meter tables are not duplicated here. #42's optional migration
  binds `catalog_license_assertion` to `item_versions(item_id, version)` and
  `catalog_organization_link` to `items(id)` with NOT VALID foreign keys, and
  reads `price_rates` in a view. Column names used there are stable in this
  draft. Open: replacing the `price_rates.meter` CHECK (13 v1 meters) with a
  foreign key to `pya_registry.rate_meter`, and adding currency and region
  foreign keys. That needs a vNext contract decision, because
  `publish_v1_pricebook` would then also have to withhold non-v1 meters so it
  never emits a v1-invalid document.
- **#43 model family/release/artifact.** New kinds are registered in
  `kind_registry` against a non-v1 `contract_versions` row. They can then be
  stored and linked (`link_types`, `item_links`) but are refused by every v1
  projection (tested). Whether #43 uses generic items plus links or dedicated
  typed tables is #43's call.
- **Sources/rights.** `sources` grants nothing. Source-use rights stay with the
  pipeline and research authorities (pipeline D-003).

## Decisions still required

1. Accept option C (or choose A or B) for #41.
2. Who owns the `catalog_store` schema and migrations in the canonical service
   database (D-004), and whether the schema name stays.
3. Wire-byte format for generated artifacts: keep PostgreSQL `jsonb::text`
   bytes stored at publication, or adopt a cross-language canonical form (for
   example RFC 8785). In both cases served bytes are stored, not regenerated.
4. Meter, currency and region binding to #42 registries (vNext contract change
   via research #40).
5. Whether pricebook, ruleset and graph adoption is needed for existing data.
6. Tenancy/RLS, retention and real role mapping (the role names in `090` are
   placeholders).
