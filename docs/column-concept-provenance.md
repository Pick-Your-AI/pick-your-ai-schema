# Proposal: bind schema fields to glossary concepts

Response to [Schema #7](https://github.com/Pick-Your-AI/pick-your-ai-schema/issues/7), inspected 2026-12-12. This is a design proposal with concrete examples, not adopted DDL or a claim that the glossary has been accepted. The repository currently has no DDL or migrations. Research #544 and the Knowledge-Base dictionary both mark these concepts draft.

## Recommendation

Keep a versioned field-to-concept mapping as schema metadata, separate from both the glossary and value provenance. A mapping identifies a field's intended meaning; evidence rows identify where a particular value came from. Use stable concept IDs as references, never labels such as `context`, `memory` or `precision`.

Do not choose the physical mapping table in this proposal. Schema #5 stores catalog `spec` as kind-dependent JSONB, while schema #4 proposes normalized release columns. First settle #41's authoring representation and the glossary source/version with the relevant owners. Then store the mapping against either qualified SQL columns or explicitly scoped JSON members. Generated SQL comments may expose approved mappings, but should not be a separately edited source of truth.

## Pinned examples

The following are exact targets in existing local proposals. Source revision and path are repeated for each repository; examples do not combine unrelated checkout revisions.

| Source | Exact target | Candidate concept and distinction | Proposal state |
| --- | --- | --- | --- |
| Schema #4, `Pick-Your-AI/pick-your-ai-schema` at `d07135d16b38673a1b9bc24b2922b9998b867267`, [`model-hierarchy/sql/001_model_hierarchy.sql`, lines 31–48](https://github.com/Pick-Your-AI/pick-your-ai-schema/blob/d07135d16b38673a1b9bc24b2922b9998b867267/model-hierarchy/sql/001_model_hierarchy.sql#L31-L48) | `model_hierarchy.model_release.context_window_tokens` | `term.context.window_tokens` (integer, tokens): publisher-declared maximum request capacity for one release. It is not the total tokens requested by a particular build (`term.context.requested_tokens`). | Candidate; exact meaning is draft in KB. Offering overrides remain route-scoped and should not be silently treated as the release default. |
| Same Schema #4 revision and SQL source, [lines 47–48](https://github.com/Pick-Your-AI/pick-your-ai-schema/blob/d07135d16b38673a1b9bc24b2922b9998b867267/model-hierarchy/sql/001_model_hierarchy.sql#L47-L48) | `model_hierarchy.model_release.max_output_tokens` | `term.model.max_output_tokens` (integer, tokens): provider's per-response generation ceiling. It is not `term.context.reserved_output_tokens`, the amount a user selection reserves. | Candidate; both concepts remain draft. |
| Schema #5, `Pick-Your-AI/pick-your-ai-schema` at `7590936ca565f3557b89e338d4e971bc1f6763fe`, [`storage/sql/020_items.sql`, lines 31–45](https://github.com/Pick-Your-AI/pick-your-ai-schema/blob/7590936ca565f3557b89e338d4e971bc1f6763fe/storage/sql/020_items.sql#L31-L45), and [`catalog-item.schema.json`, `spec_model.context_window_tokens`, lines 272–323](https://github.com/Pick-Your-AI/pick-your-ai-schema/blob/7590936ca565f3557b89e338d4e971bc1f6763fe/storage/vendor/contracts-v1/schemas/catalog-item.schema.json#L272-L323) | `catalog_store.item_versions.spec`, joined to `catalog_store.items.kind = 'model'`, member `/context_window_tokens` in `spec_model` | `term.context.window_tokens` (integer, tokens), with the same distinction from per-request budget above. | Candidate JSON-member mapping. The kind join is part of the target identity; `spec` as a whole must not receive this term. |
| Same Schema #5 revision, [`storage/sql/020_items.sql`, lines 31–45](https://github.com/Pick-Your-AI/pick-your-ai-schema/blob/7590936ca565f3557b89e338d4e971bc1f6763fe/storage/sql/020_items.sql#L31-L45), and [`catalog-item.schema.json`, `spec_accelerator.vram_gb`, lines 469–493](https://github.com/Pick-Your-AI/pick-your-ai-schema/blob/7590936ca565f3557b89e338d4e971bc1f6763fe/storage/vendor/contracts-v1/schemas/catalog-item.schema.json#L469-L493) | `catalog_store.item_versions.spec`, joined to kind `accelerator`, member `/vram_gb` in `spec_accelerator` | Possible relation to `term.memory.device_vram_gb`, but not safe to bind yet. The concept says dedicated memory and decimal GB; the field's number alone does not encode dedicated versus unified memory or establish whether source values mean GB or GiB. | Unresolved. Keep historical values and units uninterpreted until owners set a policy; do not map this field to `term.memory.unified_gb`. |
| Schema #4 at `d07135d16b38673a1b9bc24b2922b9998b867267`, [`model-hierarchy/sql/001_model_hierarchy.sql`, lines 68–80](https://github.com/Pick-Your-AI/pick-your-ai-schema/blob/d07135d16b38673a1b9bc24b2922b9998b867267/model-hierarchy/sql/001_model_hierarchy.sql#L68-L80) | `model_hierarchy.model_artifact.quantization` | Candidate `term.precision.weight` (named scheme, no scalar unit). Do not infer `term.precision.bits_per_weight` from `int4`, a `4-bit` label, or file size. A scheme name and an average numeric bits-per-parameter value have different meanings. | Candidate concept IDs remain draft; existing field does not store bits per weight. |

The dictionary examples above are from `Pick-Your-AI/Knowledge-Base` revision `de48464bda7d75b4bb7936aa80469dc228ecf4cf`, [`dictionary/terms.json`](https://github.com/Pick-Your-AI/Knowledge-Base/blob/de48464bda7d75b4bb7936aa80469dc228ecf4cf/dictionary/terms.json). Its document status is `draft`; the relevant concept IDs and their distinctions appear at [lines 7–93](https://github.com/Pick-Your-AI/Knowledge-Base/blob/de48464bda7d75b4bb7936aa80469dc228ecf4cf/dictionary/terms.json#L7-L93), [lines 202–248](https://github.com/Pick-Your-AI/Knowledge-Base/blob/de48464bda7d75b4bb7936aa80469dc228ecf4cf/dictionary/terms.json#L202-L248), and [lines 290–354](https://github.com/Pick-Your-AI/Knowledge-Base/blob/de48464bda7d75b4bb7936aa80469dc228ecf4cf/dictionary/terms.json#L290-L354). The KB commit is a separate source revision from both schema proposals.

## Proposed mapping record

Once approved, each mapping should record at least:

```yaml
state: proposed                 # approved only after owner review
schema_source:
  repository: Pick-Your-AI/pick-your-ai-schema
  commit: d07135d16b38673a1b9bc24b2922b9998b867267
  path: model-hierarchy/sql/001_model_hierarchy.sql
target:
  kind: sql_column              # or json_member
  relation: model_hierarchy.model_release
  column: context_window_tokens
term:
  repository: Pick-Your-AI/Knowledge-Base
  commit: de48464bda7d75b4bb7936aa80469dc228ecf4cf
  path: dictionary/terms.json
  id: term.context.window_tokens
  status: draft
unit_basis: tokens
review: null
```

For a JSON member, keep the containing relation and column. Add the kind discriminator, relative JSON Pointer and an independent pin for the JSON Schema artifact. The SQL column is JSONB, so its migration alone cannot identify the schema used to interpret the contents.

```yaml
schema_source:
  repository: Pick-Your-AI/pick-your-ai-schema
  commit: 7590936ca565f3557b89e338d4e971bc1f6763fe
  path: storage/sql/020_items.sql
json_schema_source:
  repository: Pick-Your-AI/pick-your-ai-schema
  commit: 7590936ca565f3557b89e338d4e971bc1f6763fe
  path: storage/vendor/contracts-v1/schemas/catalog-item.schema.json
  definition: spec_model
target:
  kind: json_member
  relation: catalog_store.item_versions
  column: spec
  discriminator: catalog_store.items.kind
  equals: model
  pointer: /context_window_tokens
```

The example uses the same term and review fields as the SQL example. Each source must resolve independently, even if both files are in one commit. Do not use wildcard indices as JSON Pointer syntax or attach one term to the entire polymorphic column.

Never follow `deprecated_by` automatically. Check the replacement definition, scope and unit, preserve the historical binding, then record a new reviewed revision if the successor is appropriate.

## Migration and review path

1. Research and Knowledge-Base owners decide which glossary artifact is canonical for schema consumers, its release/versioning policy, and who approves stable IDs. Keep the draft KB commit above as evidence only; do not import it as production seed data.
2. Catalog owners resolve #41's normalized-versus-snapshot choice and confirm whether bindings target SQL columns, JSON members, or both. Review the exact target scope and unit per field, especially route overrides, GB/GiB, dedicated/unified memory, and scheme versus bits-per-weight precision.
3. Schema maintainers approve the mapping record shape and backfill inventory. Build a deterministic migration/seed from the approved, versioned glossary source. Store term references by ID with a foreign key or equivalent integrity rule. Store target identity so SQL relation/column and JSON kind/pointer scopes cannot collide. Never resolve a mapping from a label alone.
4. Before adoption, report missing mappings, unknown IDs, deprecated IDs, ambiguous labels, unresolved scopes, and unit gaps as review findings. After approval, enforce valid references and field scopes for new or changed mappings; retain historical mapping revisions. Agree separately whether a data backfill is required and how unresolved legacy rows remain readable.
5. Have schema owners review the generated migration, source pins, complete field inventory and backfill plan; have glossary owners review term IDs/definitions/units. Run database migration/rollback and integrity checks only after the representation and source have been approved.

No SQL is added here because #7 explicitly frames its DDL as a sketch, #41 controls the storage choice, and the glossary is still draft. A passing future reference check could prove that IDs and targets resolve; it would not prove a source measurement is correct or imply adoption.
