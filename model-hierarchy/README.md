# Model hierarchy: family → release → artifact (vNext proposal)

**Status: proposal.** Contract changes go through research #40. Nothing here changes
or replaces the frozen research `contracts/v1` (tree `b1c4eaa4037f2a1e02103849064a947e758a2b40`).
This directory is additive. It creates its own `model_hierarchy` schema and has no
dependency on the other proposals in this repository.

Frozen v1 has one `model` kind. That kind cannot separate a publisher's model series,
an exact release, the downloadable files (original checkpoints, conversions,
quantizations such as GGUF variants), and the provider routes that serve a release.
This proposal adds those layers and links artifacts to inference-engine releases.
It also defines a lossless backward mapping from v1 and a forward projection back to
v1 that never invents values.

| Path | What it is |
| --- | --- |
| [`sql/001_model_hierarchy.sql`](sql/001_model_hierarchy.sql) | PostgreSQL 15+ DDL: 8 tables, 3 views |
| [`model_hierarchy.py`](model_hierarchy.py) | Standard-library reference: validator, engine-support resolver, v1 import and projection, row export for storage |
| [`fixtures/synthetic.json`](fixtures/synthetic.json) | Fictional fixture covering every layer, join and edge state |
| [`fixtures/public-evidence.json`](fixtures/public-evidence.json) | Uses only public facts pinned in pick-your-ai-research, with exact hashes where they exist |
| [`fixtures/v1/`](fixtures/v1) | Public v1 items used as mapping inputs: byte-exact proposal files, plus the model and engine items extracted from the v1 contract example |
| [`tests/test_model_hierarchy.py`](tests/test_model_hierarchy.py) | Offline unittest suite |

## Shape

```text
model_family 0..1 ──< model_release ──< model_artifact ──< model_artifact_file
                         │   ▲ derived_from       │ ▲ parent_artifact (lineage)
                         │   └────────────────────┘ │
                         ├──< model_offering >── provider_ref / offering_ref (#42)
                         │        └ optional artifact_id (a dedicated endpoint serving exact bytes)
                         │
model_artifact ──< artifact_engine_support >── engine_ref@engine_version
engine_format_list ──< engine_format          (projection of v1 inference_engine.spec.model_formats)
```

- **Family**: a discovery grouping such as a named model series. It never pins
  reproducibility. `model_release.family_id` is nullable because a release may have no
  established family yet (research crosswalk profile `family_unresolved`). A name or
  repository spelling is not evidence of membership, so the public fixture leaves every
  family unresolved.
- **Release**: one exact publisher release. It is either an immutable weights revision
  (`source_revision`) or a fixed API snapshot. Capability columns hold publisher-declared
  release defaults that use the v1 `spec_model` names and enums.
  `derived_from_release_id` carries fine-tune and derivative lineage (v1
  `fine_tuned_model.base_model_ref`).
- **Artifact**: one downloadable distribution, meaning a set of files at one repository
  revision in one format and quantization. A conversion or quantization is its own row
  with `derivation` and `parent_artifact_id`. It is never relabelled as the original
  checkpoint. `lineage_evidence` records whether the publisher, the distributor or an
  independent check established the lineage. `quantization` keeps the publisher label
  (`Q4_K_M`, `F16`). `v1_precision` is filled only when the label maps exactly to a v1
  precision enum value, so `Q4_K_M` is never recorded as `int4`.
- **Artifact file**: `sha256` is filled only when a digest was observed or published,
  with `hash_source` recording which. A repository or document revision is never a file
  hash, and the validator rejects a revision that repeats a file digest. The view
  `model_artifact_identity` derives `pinned_files`, `pinned_revision` or `locator_only`.
- **Offering**: one provider route for a release, such as direct API, a reseller API,
  weights distribution or a dedicated endpoint. Its fields are `api_selector` with
  `selector_kind` (pinned snapshot or rolling alias), region, access mode and
  route-scoped `spec_overrides`. `capability_basis` records whether the release's
  capabilities have been established *for this route*.
- **Engine support**: `artifact_engine_support` holds explicit evidenced statements for
  one exact artifact on one exact engine release, optionally scoped to a backend.
  `engine_format_list.list_complete` records the research finding that a format list is
  complete, for example the llama.cpp v0.7.0 direct loader being GGUF-only.

`NULL` in a fact column means *no assertion*. It never means false, zero, unsupported or
not applicable.

### Engine-support resolution (view `artifact_engine_resolution`, `resolve_engine_support`)

The view and the Python resolver apply the same rules in order. The first rule that
matches decides the result.

1. An explicit statement for the requested backend, then for `unscoped`, wins. Its basis
   is `explicit_documented`, `explicit_reproduced` or `explicit_conflicting_sources`.
   Conflicting sources always resolve to `unknown`.
2. If the artifact's format is missing from a list marked complete, the result is
   `unsupported` (`complete_list_omission`).
3. If the format is listed, the result is `unknown` (`format_listed_only`). A listed
   format is necessary for support but does not prove it, because architecture,
   quantization kernels and backend still matter (research COMPUTE-02/ENGINE-02/D-R3).
4. If the format is missing from an unmarked list, the result is `unknown`
   (`unmarked_list_omission`), never `unsupported`.

A CUDA reproduction says nothing about ROCm. Backend-scoped statements apply only to
their own backend.

## Backward mapping from frozen v1

A v1 `model` item binds a model to **one** `spec.provider_ref`. The real proposal
`cat.model.sonnet55_anthropic` is named "Claude Sonnet 5.5 (Anthropic direct, standard
output)". A v1 model item is therefore a release *plus a route*, and the v1 id belongs on
the offering.

| v1 field | vNext home |
| --- | --- |
| `id` | `model_offering.offering_link_id` and `v1_catalog_id` (unique) |
| `version` | `model_release.version` (exact version string, kept apart from the id, consistent with the #40 draft) |
| `name`, `status` | `model_offering.display_name`, `status`; copied to the release when import creates it |
| `spec.provider_ref` | `model_offering.provider_ref` |
| other `spec_model` keys | release columns with the same names. `model_formats` → `declared_formats`, `supported_precisions` → `declared_precisions` |
| `license.spdx_id` | `model_release.license_spdx`; the full `license` object is also kept in `v1_carry` |
| `billing_class`, `tags`, `extensions`, `description` | `model_offering.v1_carry` (offering-scoped, no column yet) |
| `provenance`, `updated_at` | `model_offering.provenance`, `updated_at` |
| `tier`, `kind`, `schema_version` | constants (`T1`, `model`, `1.0.0`) |

`import_v1_model(doc, item, release_id)` makes these choices:

- It leaves `family_id` NULL, `selector_kind` `unknown` and `access_mode` `unknown`.
  It does not assume the v1 `version` is an API selector.
- When `release_id` already exists, spec values that differ go into that offering's
  `spec_overrides`. The release is not overwritten. A different `version` is rejected.
- It sets `capability_basis` to `offering_evidence`, because the v1 item asserted these
  values for this provider.
- It creates **no artifacts**. v1 `model_formats` claims stay `declared_formats` until
  exact files are curated.

**Projection back to v1** (`project_v1_model(doc, offering_link_id)`) produces one v1
item per offering. `model_formats` is the ordered union of `declared_formats` and the
formats of the release's artifacts, or only the offering's own artifact when one is set.
`supported_precisions` is built the same way from `v1_precision`. Route overrides win
over the release values. The projection returns problems and no item when any of these
hold:

- a required `spec_model` field, `status`, `provenance` or `updated_at` is not established
- `capability_basis` is not `offering_evidence`, so release-level limits are never copied
  to an unverified route
- the id does not match the v1 id pattern

The tests round-trip the public Sonnet 5.5 proposal and the v1 contract example
exactly (JSON-equal). They also validate the projected items against the frozen v1 JSON Schema.

**Projection losses.** These do not appear in v1 output: families, artifacts, files and
hashes, lineage, quantization labels without an exact precision, selectors, regions,
engine support and `list_complete`.

**Other v1 kinds (mapping rule only, not implemented here):**

- `fine_tuned_model` maps to a release with `derived_from_release_id` set to the base,
  plus an `adapter` or `merged` artifact.
- `embedding_model` maps to a release with `model_type = embedding`. Its embedding fields
  need T1-TAX1 / #40.
- `model_provider` stays the provider entity behind `provider_ref` (#42).
- `inference_engine` maps to `engine_format_list` / `engine_format` through
  `engine_rows_from_v1`, with `list_complete` taken from reviewed research rather than
  from v1.

## Use by storage work (#41) and IDs (#40)

- A hierarchy document is a JSON object with one array per table. Each row uses exactly
  the SQL column names. `table_rows()` emits insert-ready rows in parent-first order
  (`TABLE_ORDER`), so storage can load normalized tables or keep the document as a
  snapshot without remapping.
- The #41 draft's `catalog_store.item_versions(item_id, version)` maps to
  `(model_offering.v1_catalog_id, model_release.version)` for v1-derived rows. A
  later migration can add a nullable FK from `model_offering` to that table. The FK is
  left out here so this proposal stays valid on its own.
- IDs are opaque text, 3–120 characters (the v1 id pattern limit, matching the #40 draft at `4a18d25`), until #40 picks a scheme. `v1_catalog_id` still
  enforces the v1 pattern. The public fixture uses readable placeholder ids; changing
  them to #40 ids changes no structure.
- `provider_ref` and `offering_ref` are plain text until #42 lands provider and
  provider-offering tables. `offering_ref` already accepts catalog-pipeline
  `provider_offering` URNs.

## Alignment with public pipeline types

- catalog-pipeline `schemas/v0.1/catalog-record.schema.json` (main `a568ef2`) and the PR
  #114 envelope (`0f8558a`) both name `model_family`, `model_release`, `model_artifact`,
  `provider_offering` and `runtime`. They also name the relations `member_of`,
  `offered_by`, `runs_on`, `supports` and `derived_from`. Each relation has a home here:

  | Relation | vNext home |
  | --- | --- |
  | `member_of` | `family_id` |
  | `offered_by` | `model_offering` |
  | `supports` / `runs_on` | `artifact_engine_support` |
  | `derived_from` | `derived_from_release_id`, `parent_artifact_id` |

- The pipeline's `unknown` / `unsupported` / `not_applicable` field states are not
  columns here. NULL means no assertion, and the explicit unknown support outcome is a
  value of `artifact_engine_support.support`. A pipeline-to-table adapter is follow-up
  work once the pipeline draft is adopted.

## Sources (public, pinned)

All facts come from pick-your-ai-research at `01608126652bd67bafd61763039a2e2d9ffaf8e1`
unless another commit is given.

| Source | Used for |
| --- | --- |
| `contracts/v1/schemas/catalog-item.schema.json` (blob `d4576e9`), `common.schema.json` | v1 field names, enums and conformance |
| `contracts/v1/examples/catalog.json` (blob `062af97`) | fictional v1 model and engine items in `fixtures/v1/contract-example-items.json` |
| `catalog/proposals/t1-model-sonnet55-anthropic.json` (blob `d60ffa9`) | real v1 model item, round-trip input |
| `catalog/proposals/t2-engine-llama-cpp-v0.7.0.json` (`14d3fe1`), `t2-engine-vllm-v0.31.0.json` (`e3ed6c8`) | engine format lists |
| `research/T2-infrastructure/inference-engine.md`, `rules/engine-compatibility.md` | llama.cpp GGUF-only complete-list finding (E13/E27); unmarked lists are not negative evidence |
| `research/T1-model-selection/artifact-notices.md` | Qwen3-8B revision `b968826…`, 15-file inventory, LICENSE SHA-256 |
| `research/market/measurements/mr09-smollm2-artifacts.json`, `evidence/mr09-smollm2-135m-instruct.json` | SmolLM2-135M-Instruct revision `12fd25f…` with every file hashed |
| `evidence/mr09-smollm2-f16-gguf.json` | bartowski F16 GGUF `09816ac…`, SHA-256 and size; lineage unverified |
| `research/T1-model-selection/ai-model.md`, `rules/model-offering.md` | separating identity from route; Bedrock as a second offering of the same release; no family inferred from names |
| PR #526 `research/T1-model-selection/identity-crosswalk/README.md` (`2c92bee`) | document revision ≠ checkpoint hash; `family_unresolved` / `checkpoint_unresolved` profiles |
| `model-family-contract-proposal.md` (T1-TAX1) | non-token limits stay out of scope; this proposal does not add token-only assumptions |

## Checks

```bash
python3 -m unittest discover -s model-hierarchy/tests -v
python3 model-hierarchy/model_hierarchy.py model-hierarchy/fixtures/*.json
# optional: frozen v1 schema conformance and a real PostgreSQL run
PYA_V1_SCHEMA_DIR=/path/to/research/contracts/v1/schemas \
PYA_PG_BIN=/path/to/postgresql/bin \
python3 -m unittest discover -s model-hierarchy/tests -v
```

The SQLite path executes the whole DDL, all constraints and all three views. It also
checks that the views agree with the Python resolver. The PostgreSQL path initializes a
throwaway cluster, applies the DDL, loads both fixtures, compares the view with the
resolver and removes the cluster.

## Open decisions

1. **#40**: accept the family/release/artifact/offering split, the ID scheme to replace
   the placeholder ids, and whether the v1 id stays on the offering.
2. **#41**: whether `model_offering` gains an FK to `catalog_store.item_versions`, and
   where provenance lives (per-row JSON here, or a shared provenance table).
3. **#42**: provider and provider-offering tables, which turn `provider_ref` and
   `offering_ref` into FKs.
4. **#10/#11 engine owners**: who maintains `list_complete` and backend-scoped support
   statements, and whether per-tuple keys (engine build, plugin version) need columns
   beyond `engine_version`.
5. Context-window semantics (native vs extended vs config), which T1 keeps note-only.
   The Qwen3-8B release leaves `context_window_tokens` empty until this is decided.
