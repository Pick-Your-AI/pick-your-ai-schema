# Proposal: versioned field-to-concept provenance

Design-only response to [Schema #7](https://github.com/Pick-Your-AI/pick-your-ai-schema/issues/7), inspected 2026-12-08. Main `dd1997f` has a draft glossary but no DDL/migrations. The proposals below are not adopted schema; the referenced domain concepts are still draft. This note neither imports a glossary nor changes SQL, contracts, pipeline checks or stored data.

## Existing work and the remaining gap

| Pinned proposal | Existing responsibility | What this note adds |
| --- | --- | --- |
| [#2 registries](https://github.com/Pick-Your-AI/pick-your-ai-schema/blob/054311a1f27ea7b320bb7c4821b55182c9062e18/registries/migrations/0001_registries.up.sql) | Organization, license, region, currency and rate-meter identities. | No competing registry; vocabulary provenance is a different reference. |
| [#3 identity](https://github.com/Pick-Your-AI/pick-your-ai-schema/blob/cba29ba1e30cfcfc0d1259718f10a8ecba59d0a5/identity/schema.sql) | Entity IDs, versions and exact aliases. | A concept ID names meaning, not a catalog entity; do not reuse entity aliases to resolve ambiguous term labels. |
| [#4 hierarchy](https://github.com/Pick-Your-AI/pick-your-ai-schema/blob/d07135d16b38673a1b9bc24b2922b9998b867267/model-hierarchy/sql/001_model_hierarchy.sql) | Release, artifact and offering fields; record provenance and artifact identity. | Bind an exact field meaning to an exact glossary source, separately from the evidence supporting a value. |
| [#5 storage](https://github.com/Pick-Your-AI/pick-your-ai-schema/blob/7590936ca565f3557b89e338d4e971bc1f6763fe/storage/sql/020_items.sql) | Normalized authoring rows with kind-specific `spec` JSONB, value evidence and immutable publication proposals. | Locate both SQL columns and scoped JSON members; do not label an entire polymorphic JSONB column with one concept. |

Inspection of these four proposal trees found no term registry or field-to-concept mapping. [Research #544's draft](https://github.com/Pick-Your-AI/pick-your-ai-research/blob/5e5b011a48efa1fb65bb2bf2bc9e5128e23e8d6a/contracts/v1/glossary/README.md) defines concept/contract references, not database bindings. The [current KB term source](https://github.com/Pick-Your-AI/Knowledge-Base/blob/2927363c509d91bd800086ca124be5f181ae9a02/dictionary/terms.json) carries matching definitions/units for the examples below, including explicit memory-unit gaps. Existing local [GLOSSARY.md](../GLOSSARY.md) does not settle consumer adoption or storage representation.

## Proposed representation and provenance

Agree on a reviewable mapping manifest before choosing its database representation. Each binding records: the schema source repository/revision/path; target kind (`sql_column` or `json_member`); qualified relation and column; JSON object scope/kind and relative pointer when needed; stable `term_id`; immutable glossary repository/revision/path and declared release version if one exists; concept status; value unit and unit basis; mapping disposition and review receipt. Pin the source artifact, not just a mutable URL or label. A changed schema or glossary revision requires a new reviewed binding revision, not silent reinterpretation of old records.

For JSON members, the object scope is a separate selector, not a JSON Pointer. For example, select `BuildSnapshot.selections` elements with `kind=context_policy`, then resolve `/settings/reserved_output_tokens` relative to each selected object. Do not treat `*` as a JSON Pointer token or assume array index zero means the context policy. For `item_versions.spec`, the scope includes the joined item's catalog kind. If a scope cannot express the meaning safely, mark it unresolved rather than binding the whole column.

Illustrative annotation for an actual #4 column (proposed metadata, not a migration or accepted record):

```yaml
mapping_state: proposed
schema_source: https://github.com/Pick-Your-AI/pick-your-ai-schema/blob/d07135d16b38673a1b9bc24b2922b9998b867267/model-hierarchy/sql/001_model_hierarchy.sql
target:
  kind: sql_column
  relation: model_hierarchy.model_release
  column: context_window_tokens
term_id: term.context.window_tokens
glossary_source: https://github.com/Pick-Your-AI/Knowledge-Base/blob/2927363c509d91bd800086ca124be5f181ae9a02/dictionary/terms.json
glossary_version: null
concept_status: draft
value_unit: tokens
review_receipt: null
```

`glossary_version` and `review_receipt` remain null: that KB terms file declares no release-version field, and no binding approval is recorded. `concept_status=draft` is read from the source, not upgraded by this note. A source commit remains mandatory even when a version label is later adopted.

After the representation decision, a relational registry plus mapping table is preferable for queryable reference checks; generated column comments may expose the same IDs to developers. Comments alone should not become a second editable authority. A JSON-snapshot design still needs member-level bindings rather than invented flattened columns. Neither choice is made executable here.

## Concrete field examples and guardrails

All mappings in this table are proposals. A valid ID or compatible numeric type is necessary but does not establish semantic agreement.

| Actual proposal target | Candidate concept / unit | Required distinction or unresolved decision |
| --- | --- | --- |
| #4 `model_hierarchy.model_release.context_window_tokens` ([line 47](https://github.com/Pick-Your-AI/pick-your-ai-schema/blob/d07135d16b38673a1b9bc24b2922b9998b867267/model-hierarchy/sql/001_model_hierarchy.sql#L47)); alternatively #5 `catalog_store.item_versions.spec`, kind `model`, pointer `/context_window_tokens` ([spec definition](https://github.com/Pick-Your-AI/pick-your-ai-schema/blob/7590936ca565f3557b89e338d4e971bc1f6763fe/storage/vendor/contracts-v1/schemas/catalog-item.schema.json#L320)) | `term.context.window_tokens`; integer tokens | Publisher release default versus provider-route assertion must remain scoped. #4's offering overrides do not prove every route has the release default. Do not confuse with a requested-token budget. |
| #4 `model_release.max_output_tokens` ([line 48](https://github.com/Pick-Your-AI/pick-your-ai-schema/blob/d07135d16b38673a1b9bc24b2922b9998b867267/model-hierarchy/sql/001_model_hierarchy.sql#L48)) | `term.model.max_output_tokens`; integer tokens | Provider capability ceiling, not the user's reserved reply budget. |
| #5's **vendored reference** `ai_builder.build_revisions.body` ([line 52](https://github.com/Pick-Your-AI/pick-your-ai-schema/blob/7590936ca565f3557b89e338d4e971bc1f6763fe/storage/vendor/contracts-v1/sql/postgres_reference.sql#L52)); context-policy selection member `/settings/reserved_output_tokens` ([Research selection schema](https://github.com/Pick-Your-AI/pick-your-ai-research/blob/7cef14b2e25fb099815a7db095832d77b856517d/contracts/v1/schemas/selection.schema.json#L180)) | `term.context.reserved_output_tokens`; integer tokens | This is a user selection value, not a normalized catalog column. The reference body exists in #5's vendor tree; this proposal does not add build storage or flatten selections. [The existing rule](https://github.com/Pick-Your-AI/pick-your-ai-research/blob/7cef14b2e25fb099815a7db095832d77b856517d/contracts/v1/baseline/core-ruleset.json#L175) compares reserve to the separate model maximum. |
| #5 `item_versions.spec`, kind `accelerator`, pointer `/vram_gb` ([line 490](https://github.com/Pick-Your-AI/pick-your-ai-schema/blob/7590936ca565f3557b89e338d4e971bc1f6763fe/storage/vendor/contracts-v1/schemas/catalog-item.schema.json#L490)) | Candidate `term.memory.device_vram_gb`, whose draft unit is `GB (10^9 bytes)` | **Unresolved for a blanket binding.** The field does not distinguish dedicated from unified memory or settle legacy GB/GiB evidence. `term.memory.unified_gb` means CPU/GPU-shared memory and has no corresponding dedicated field in these proposals. Do not invent a unified-memory column, treat it as dedicated VRAM, or reinterpret historical values from the suffix alone. |
| #4 `model_artifact.quantization` and `v1_precision` ([lines 78–79](https://github.com/Pick-Your-AI/pick-your-ai-schema/blob/d07135d16b38673a1b9bc24b2922b9998b867267/model-hierarchy/sql/001_model_hierarchy.sql#L78)) | Candidate `term.precision.weight`; named scheme, no numeric unit | Exact scheme labels and the coarse v1 enum are not interchangeable. `term.precision.bits_per_weight` is a separate numeric quantity with unit `bits/parameter`; no field for it exists here. Do not infer it from “4-bit,” an enum label or file size without the required denominator/method. |
| #5 `catalog_store.price_rates.amount` and derived `amount_numeric` ([lines 24–25](https://github.com/Pick-Your-AI/pick-your-ai-schema/blob/7590936ca565f3557b89e338d4e971bc1f6763fe/storage/sql/030_rates_rules_edges.sql#L24)) | No weight-precision concept | SQL numeric representation/decimal preservation is not model numeric precision. Keep the original exact decimal string, currency and meter semantics separate; this is not a new price-term definition or a change to their storage. |

Units require an explicit reviewed binding, not a guess from a column name. Retain source unit and conversion basis separately from an adopted canonical unit; unknown units remain unknown. A known GiB observation can only be converted under an approved policy with its source value preserved. The draft glossary itself records GB/GiB as unresolved in v1, and `unified_gb` currently says only “GB.” Importing those strings does not settle every existing value. Missing values remain distinct from zero; an enum scheme has no scalar measurement unit.

## Deprecation and enforcement timing

Pin historical bindings to their original glossary revision. Import `status` and `deprecated_by` as source data; retain the deprecated ID and definition for interpreting existing snapshots. Never follow a successor automatically: a replacement may alter unit, scope or meaning and needs an explicit mapping/data-migration review. Labels are lookup aids, not foreign keys; unknown or ambiguous labels cannot silently mint a stable concept ID.

During draft review, report missing bindings, unresolved scopes/units and deprecated candidates as findings; do not fail existing migrations, modify data or imply an adopted glossary. Once owners approve the source/version, storage representation, coverage and unit policy, enforce them for **new or changed** bindings: target exists at the pinned schema, concept exists in the adopted dictionary, disposition permits use, units and scope match, and no deprecated reference is newly introduced. Historical readability and intentional backfill/migration need their own policy. A passing reference check establishes referential consistency, not source truth, database acceptance or publication eligibility.

Owner decisions remaining on #7: adopt one canonical glossary source/profile with Research/KB owners; resolve #5's representation and #4's semantic scopes; decide memory-unit/discriminator gaps and precision projection handling; agree review/backfill/deprecation rules and enforcement rollout. This note proposes no DDL, glossary edits, database installation or pipeline implementation, and does not complete #7.
