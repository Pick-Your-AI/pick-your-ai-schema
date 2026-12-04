# Proposed contract amendments (vNext) for registries

Status: **proposal for research #40**. None of these changes `contracts/v1`.
v1 documents stay valid and unchanged. Each amendment would ship with a reviewed
next contract version, which carries its generator, schemas, fixtures and tests
together, as [ADOPTION.md](https://github.com/Pick-Your-AI/pick-your-ai-research/blob/01608126652bd67bafd61763039a2e2d9ffaf8e1/contracts/v1/ADOPTION.md)
requires.

The `registries/` database tables work without these amendments. They map v1
strings through `legacy_value_mapping`. The amendments only let new documents
carry registry references directly.

## A1. Organization references

- Add the optional `organization_refs` to `CatalogItem`. It is an array of
  `{organization_id, role}`, where `role` is one of `publisher`, `operator`,
  `manufacturer`, `infrastructure_host` or `distributor`.
- Keep `accelerator.spec.vendor` as display text, deprecated in favour of a
  `manufacturer` ref.
- **Migration impact:** additive. A producer can fill refs from
  `catalog_organization_link` and the vendor aliases. A consumer that ignores
  the new field keeps working. Readers of the `vendor` string are unaffected
  until the field is removed in a later major version.

## A2. License expression and references

- `CatalogItem.license.spdx_id` becomes `license.expression`: an SPDX license
  expression whose identifiers are SPDX-listed or `LicenseRef-pya-*`. Add the
  explicit `license.state`: `known`, `unknown` or `not_applicable`. An absent
  `license` object still means "no assertion".
- `model.spec.license_ref` (an opaque string) is replaced by
  `license.expression` with a `LicenseRef-pya-*` ID. The terms URL moves to
  the license registry's `reference_uri`.
- **Migration impact:** a breaking rename. At research `0160812665`, 55
  `spdx_id` values copy over unchanged. The 2 `license_ref` URLs map to
  `LicenseRef-pya-openai-services-agreement` and
  `LicenseRef-pya-anthropic-commercial-terms` (see `0003` backfill). Items
  with no license field stay absent; they do not become `unknown`. The intake
  rules in the research repository and the evidence-review note in
  ADOPTION.md must be updated.

## A3. Scoped regions

- Wherever v1 has a region string, vNext adds a sibling `region_ref`:
  `{scope_organization_id, provider_code}`. The free string stays for display
  and for vendor spellings that are not registered yet.
- **Migration impact:** additive. At `0160812665`, every non-fixture region
  value (11) resolves with the item's operator or host link. v1 fixture
  regions (`us-east-fixture`) are not migrated. Rates without a region stay
  without one: no default region is inferred. Compatibility rules that compare
  regions must compare `region_ref`, not strings. This affects rule authors
  in the catalog-pipeline and research repositories.

## A4. ISO 4217 currency

- Narrow `common.currency` from `^[A-Z]{3}$` to "a code in the currency
  registry with status `active`". Historic codes are accepted only in
  documents with an older `schema_version`. `XXX` and other special codes
  are refused in `money`.
- **Migration impact:** tightening. All 27 currency values at `0160812665`
  are `USD`, and the 30 in research PR #532 are `USD` too, so no public
  document changes. Validators need the registry or a generated enum.

## A5. Egress rate meters

- Add `egress_internet_gb` and `egress_inter_region_gb` to the pricebook
  `meter` enum, each documented with direction, scope and "byte definition
  follows the vendor".
- A present rate of `0` is a known free price. Missing egress rates remain
  uncovered: the cost estimate puts them in `warnings`, and `coverage` stays
  `partial`.
- **Migration impact:** additive to the enum. v1 consumers that switch on the
  meter must handle or reject the new values. In #41 storage, the
  `catalog_store.price_rates.meter` `CHECK` must accept them or reference
  `rate_meter`. Two public rates (`hf-aws-l4-replica-hour` and
  `r2-standard-storage`) mention transfer in their conditions. Research can
  then add egress rates such as the example in
  `examples/pricebook-egress.vnext.json`.

## Affected workstreams

| Workstream | Amendments |
| --- | --- |
| research (contract, intake, pricing proposals) | A1–A5 |
| catalog-pipeline (record envelope `organization` kind, rules) | A1, A3 |
| schema storage #41 (`catalog_store`) | A2 (license column), A3, A4, A5 |
| datasets (`publisher` string, PR #90) | A1 (optional publisher ref) |
| hardware (vendor strings in PR #2) | A1 (new organization rows needed before mapping) |
