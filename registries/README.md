# Registries: organizations, licenses, regions, currencies and rate meters

Proposal for internal-discussion #42 (part of #19). Contract changes go through
research #40. Status: **draft for review**. Nothing here changes the frozen
contract `contracts/v1` in pick-your-ai-research.

Contract v1 stores these values as plain strings:

| v1 location | v1 type | What is missing |
| --- | --- | --- |
| `accelerator.spec.vendor` | free string | No organization entity. The same company can also be a model publisher, an API operator or a cloud host. |
| `model.spec.license_ref` | opaque string ([ADOPTION.md](https://github.com/Pick-Your-AI/pick-your-ai-research/blob/01608126652bd67bafd61763039a2e2d9ffaf8e1/contracts/v1/ADOPTION.md)) | No format or registry. Public items put a terms URL here. |
| `CatalogItem.license.spdx_id` | free string | No check that the value is a valid SPDX expression or a known ID. |
| `*.region`, `spec.regions`, `supported_regions`, `allowed_regions` | free string | Region codes have no scope. `us-east-1` is only meaningful within one provider. |
| `money.currency`, `cost_policy.default_currency` | `^[A-Z]{3}$` | Accepts any three letters, including withdrawn and special codes. |
| `Pricebook.rates[].meter` | 13-value enum | No egress or data-transfer meter ([PRICING_AND_GATES.md](https://github.com/Pick-Your-AI/pick-your-ai-research/blob/01608126652bd67bafd61763039a2e2d9ffaf8e1/contracts/v1/docs/PRICING_AND_GATES.md)). |

## Layout

| Path | Contents |
| --- | --- |
| `seed/*.csv` | The registry data: the single source for reviewers and generators. |
| `migrations/0001_registries.up.sql` / `.down.sql` | Additive DDL: 11 tables, no change to `ai_builder.*`. |
| `migrations/0002_seed.sql` | Generated from `seed/`. |
| `migrations/0003_backfill_research_016081266526.sql` | Generated demonstration backfill: legacy mappings and license assertions from the public crosswalk. |
| `migrations/optional/0101_bind_catalog_store.*.sql` | Optional binding to the #41 normalized storage draft. |
| `tools/registry.py` | Seed checker, SQL generator and v1 crosswalk. Standard library only. |
| `checks/research-016081266526.crosswalk.json` | Expected crosswalk of public research at `0160812665`. |
| `tests/` | Offline tests: SQLite plus an opt-in throwaway PostgreSQL cluster. |
| `vnext/CONTRACT_AMENDMENTS.md` | Proposed contract changes for #40, with their migration impact. |
| `vnext/examples/pricebook-egress.vnext.json` | An egress rate taken from public research. v1 rejects it. |

## Entities and relations

```text
organization ─┬─< organization_alias              (v1 vendor strings, display names)
              ├─< catalog_organization_link >──── catalog item id (role: publisher |
              │                                    operator | manufacturer |
              │                                    infrastructure_host | distributor)
              ├─< license (LicenseRef publisher)
              └─< region (scope_organization_id, provider_code) UNIQUE
license ─< license_expression_term >─ license_expression ─< catalog_license_assertion
currency (ISO 4217: active | historic | special)
rate_meter (v1 | vnext_proposed | vnext_accepted | deprecated; transfer direction/scope)
legacy_value_mapping (registry, source_field, raw_value, scope_key) → resolution
```

- **Organization** is a company or group. It is not a catalog component.
  `cat.model_provider.aws_bedrock` stays a v1 `model_provider` item, linked
  to `org.amazon-web-services` with the role `operator`. Hugging Face
  Endpoints on AWS links to Hugging Face (`operator`) and to AWS
  (`infrastructure_host`). Public sources do not state legal names or parent
  companies, so the registry leaves them out.
- **License** IDs are SPDX-listed IDs or project `LicenseRef-pya-*` IDs. A
  `LicenseRef-pya-*` ID stands for proprietary terms, such as an API services
  agreement, and requires a publisher organization and a reference URI. An
  item's license is a full SPDX expression (`Apache-2.0 OR MIT`), split into
  terms that use foreign keys.
- **Region** is identified by `(scope organization, provider code)`. The code
  keeps the vendor's spelling, for example Runpod's `US-KS-2`. Broad selectors
  such as Modal's `us` and `eu` are `provider_location_selector`, not data
  centers. A raw region string takes its scope from the catalog item's
  `infrastructure_host` link, or else from its `operator` link.
- **Currency** follows ISO 4217. Historic codes such as `DEM` remain so that
  old documents can still be classified. The special code `XXX` is
  recognized and refused as a price currency.
- **Rate meter** contains the 13 v1 meters plus the proposed
  `egress_internet_gb` and `egress_inter_region_gb`. A `data_transfer` meter
  must have a direction and a scope.

## Known, unknown and legacy values

Each raw v1 value gets exactly one **resolution**. A value missing from the
document is a separate case: it gets no row, because the document makes no
assertion. The registries never turn a missing or unknown value into `false`,
zero or a default.

| Resolution | Meaning | Example |
| --- | --- | --- |
| `resolved` | Exact registry match | `USD`, `gpu_hour`, `us-east-1` scoped to AWS |
| `resolved_alias` | Matched through an alias, case folding or a terms URI | `NVIDIA` → `org.nvidia`. The OpenAI terms URL → `LicenseRef-pya-openai-services-agreement` |
| `unknown` | The field is present, but the source makes no determination | SPDX `NOASSERTION`, `NONE` |
| `unrecognized` | Well-formed but not in the registry yet. Needs review, not rejection | `ABC`, `GPL-3.0-only`, an unseen vendor |
| `invalid` | Malformed | `usd`, `MIT and Apache-2.0` |
| `unscoped` | A region code with no scoping organization | A rate whose item has no operator or host link |
| `fictional_fixture` | Synthetic v1 example data | `us-east-fixture`, `TEST-ONLY`, `Fixture Hardware Inc.` |
| `historic` | A withdrawn ISO code | `DEM` |
| `special_code` | An ISO special code | `XXX` |
| `vnext_only` | A proposed meter that v1 rejects | `egress_internet_gb` |

The same rule applies to egress. A rate of `0` for `egress_internet_gb` is a
**known** zero, for example R2's free Internet egress in the vNext example. If
no egress rate exists, egress is **uncovered**. The crosswalk lists every v1
rate whose conditions mention transfer or egress under `transfer_coverage`.

## Reproducible check against public examples

```sh
python3 registries/tools/registry.py check
python3 registries/tools/registry.py crosswalk \
  --git-root <pick-your-ai-research checkout> \
  --rev 01608126652bd67bafd61763039a2e2d9ffaf8e1 \
  | diff - registries/checks/research-016081266526.crosswalk.json
```

The crosswalk reads `catalog/proposals`, `pricing/proposals` and
`contracts/v1/examples` with `git show`, so the source checkout is never
modified. Results at that commit:

- 146 values: 27 currency, 58 license, 17 organization, 18 meter and 26 region.
- Every non-fixture value is `resolved` or `resolved_alias`. The 17 v1 example
  values are `fictional_fixture`.
- 67 non-fixture catalog items make **no license assertion**. The counts by
  kind are in `license_no_assertion_by_kind`. This is "absent", which differs
  from "unknown".
- 2 rates mention transfer or egress but have no v1 meter for it:
  `hf-aws-l4-replica-hour` and `r2-standard-storage`.

With `--paths pricing/proposals`, the same command against open research
PR #532 (`bb95bce5`) resolves its 30 currencies, 30 meters and 2 AWS regions.

## Migrations

```sql
CREATE SCHEMA pya_registry; SET search_path = pya_registry;
\i registries/migrations/0001_registries.up.sql
\i registries/migrations/0002_seed.sql
\i registries/migrations/0003_backfill_research_016081266526.sql
-- revert: \i registries/migrations/0001_registries.down.sql
```

Regenerate the generated files after editing `seed/` or the checked-in
crosswalk:

```sh
python3 registries/tools/registry.py seed-sql --out registries/migrations/0002_seed.sql
python3 registries/tools/registry.py backfill-sql \
  --crosswalk registries/checks/research-016081266526.crosswalk.json \
  --out registries/migrations/0003_backfill_research_016081266526.sql
```

### With and without normalized storage (#41)

Live v1 storage keeps catalog items only inside JSON snapshots
(`ai_builder.catalog_snapshots`). For that reason, catalog item IDs in
`catalog_organization_link` and `catalog_license_assertion` are plain text.
The registries work alone on top of v1.

When the #41 draft schema `catalog_store` is present,
`optional/0101_bind_catalog_store.up.sql` adds the following:

- `catalog_license_assertion (catalog_item_id, catalog_item_version)` →
  `catalog_store.item_versions (item_id, version)`. This is a composite
  foreign key that binds the exact version.
- `catalog_organization_link (catalog_item_id)` → `catalog_store.items (id)`.
  This binding is at the identity level, because links do not depend on a
  version.
- Both keys are added `NOT VALID`. New rows are checked immediately. Rows
  backfilled before their item versions existed are listed in
  `pya_registry.unbound_catalog_refs`. Run `VALIDATE CONSTRAINT` once that
  view is empty.
- `pya_registry.price_rate_resolution` is a read-only view that resolves
  `catalog_store.price_rates` meters, currencies and scoped regions. A NULL
  region is reported as `absent`.

The binding does not alter `catalog_store` tables. Storing egress rates
requires the #41 owner to replace the v1 meter `CHECK` on
`catalog_store.price_rates` with a reference to `rate_meter`, and also needs a
vNext contract decision. See the amendments document.

## Tests

```sh
python3 -m unittest discover -s registries/tests -v
# Optional, real PostgreSQL in a temporary cluster on a Unix socket:
PYA_PG_BIN=/path/to/postgresql/bin \
PYA_CATALOG_STORE_SQL=/path/to/issue-41/storage/sql \
PYA_RESEARCH_ROOT=/path/to/pick-your-ai-research \
  python3 -m unittest discover -s registries/tests -v
```

## Decisions still required

1. The ID scheme (#40). Seeds use v1-compatible `org.*` and `region.<org>.<code>` IDs. If #40 picks another scheme, the seed IDs and the generated SQL need a mechanical rename.
2. Accepting the contract amendments in `vnext/CONTRACT_AMENDMENTS.md` through #40.
3. The registry source for currencies and SPDX IDs. The seeds contain only values that public research uses, plus a few common codes. Loading the full ISO 4217 and SPDX license lists needs a pinned upstream version and a decision on update cadence.
4. How `LicenseRef-pya-*` IDs are named and who reviews terms documents.
5. Whether the registries belong in a separate schema (`pya_registry`) or inside `catalog_store`, decided together with #41.
