-- PYA registries proposal, migration 0001 (additive).
-- Target: PostgreSQL 15+. Run inside a dedicated schema, for example:
--   CREATE SCHEMA IF NOT EXISTS pya_registry; SET search_path = pya_registry;
-- The statements avoid PostgreSQL-only syntax so the offline tests can also
-- apply them to SQLite. They neither read nor alter the frozen contract v1
-- reference tables (ai_builder.*); v1 JSON documents keep their raw strings.
-- Catalog item IDs are plain text here: catalog items live in immutable JSON
-- snapshots, so the link tables cannot hold a foreign key to them.

CREATE TABLE organization (
    id text PRIMARY KEY CHECK (length(id) BETWEEN 3 AND 120 AND id = lower(id)),
    display_name text NOT NULL CHECK (length(display_name) BETWEEN 1 AND 180),
    homepage_uri text,
    status text NOT NULL CHECK (status IN ('active', 'inactive', 'merged')),
    merged_into_id text REFERENCES organization (id),
    source_uri text NOT NULL,
    notes text,
    created_at timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK ((status = 'merged') = (merged_into_id IS NOT NULL)),
    CHECK (merged_into_id IS NULL OR merged_into_id <> id)
);

-- Alternative spellings that resolve to one organization. alias_normalized is
-- lower(alias); lookups are case-insensitive but a case-only match is still
-- reported as an alias resolution, never as an exact one.
CREATE TABLE organization_alias (
    alias_kind text NOT NULL CHECK (alias_kind IN
        ('display_name', 'legal_name', 'former_name', 'v1_vendor_string')),
    alias text NOT NULL CHECK (length(alias) >= 1),
    alias_normalized text NOT NULL,
    organization_id text NOT NULL REFERENCES organization (id),
    CHECK (alias_normalized = lower(alias)),
    PRIMARY KEY (alias_kind, alias_normalized)
);

-- Identity-level relation between a catalog item and the organizations behind
-- it. One item may have several roles (operator plus infrastructure host).
CREATE TABLE catalog_organization_link (
    catalog_item_id text NOT NULL,
    organization_id text NOT NULL REFERENCES organization (id),
    role text NOT NULL CHECK (role IN
        ('publisher', 'operator', 'manufacturer', 'infrastructure_host', 'distributor')),
    source_uri text NOT NULL,
    PRIMARY KEY (catalog_item_id, organization_id, role)
);

-- License identifiers usable inside SPDX license expressions: SPDX-listed IDs
-- and project LicenseRef- IDs for proprietary terms (service agreements).
CREATE TABLE license (
    id text PRIMARY KEY,
    name text NOT NULL,
    kind text NOT NULL CHECK (kind IN ('spdx_listed', 'license_ref')),
    document_kind text NOT NULL CHECK (document_kind IN
        ('license', 'service_terms', 'eula', 'other')),
    reference_uri text NOT NULL,
    publisher_organization_id text REFERENCES organization (id),
    CHECK ((kind = 'license_ref') = (substr(id, 1, 11) = 'LicenseRef-')),
    CHECK (kind = 'spdx_listed' OR publisher_organization_id IS NOT NULL)
);

-- A canonical SPDX expression string ("Apache-2.0 OR MIT") and its terms.
CREATE TABLE license_expression (
    id text PRIMARY KEY CHECK (length(id) >= 1),
    is_simple boolean NOT NULL
);

CREATE TABLE license_expression_term (
    expression_id text NOT NULL REFERENCES license_expression (id) ON DELETE CASCADE,
    license_id text NOT NULL REFERENCES license (id),
    or_later boolean NOT NULL DEFAULT FALSE,
    exception_id text,
    PRIMARY KEY (expression_id, license_id)
);

-- What one catalog item version says about its license. A field that is
-- absent in the source document produces no row (no assertion). 'unknown'
-- and 'legacy_unresolved' rows keep the raw value and a reason.
CREATE TABLE catalog_license_assertion (
    catalog_item_id text NOT NULL,
    catalog_item_version text NOT NULL,
    source_field text NOT NULL CHECK (source_field IN ('license.spdx_id', 'spec.license_ref')),
    state text NOT NULL CHECK (state IN
        ('known', 'unknown', 'not_applicable', 'legacy_unresolved')),
    expression_id text REFERENCES license_expression (id),
    raw_value text,
    reason text,
    source_uri text,
    PRIMARY KEY (catalog_item_id, catalog_item_version, source_field),
    CHECK ((state = 'known') = (expression_id IS NOT NULL)),
    CHECK (state = 'known' OR reason IS NOT NULL)
);

-- Regions exist only within the organization that defines their codes.
-- "us-east-1" alone is not an identity; (scope, provider_code) is.
CREATE TABLE region (
    id text PRIMARY KEY,
    scope_organization_id text NOT NULL REFERENCES organization (id),
    provider_code text NOT NULL CHECK (length(provider_code) >= 1),
    region_kind text NOT NULL CHECK (region_kind IN
        ('provider_region', 'provider_location_selector', 'provider_zone')),
    parent_region_id text REFERENCES region (id),
    country_code text CHECK (country_code IS NULL
        OR (length(country_code) = 2 AND country_code = upper(country_code))),
    status text NOT NULL CHECK (status IN ('active', 'retired')),
    source_uri text NOT NULL,
    notes text,
    UNIQUE (scope_organization_id, provider_code)
);

-- ISO 4217. Historic codes stay for legacy documents; special codes (XXX)
-- are recorded so they can be recognised and refused as a price currency.
CREATE TABLE currency (
    code text PRIMARY KEY CHECK (length(code) = 3 AND code = upper(code)),
    numeric_code text NOT NULL UNIQUE CHECK (length(numeric_code) = 3),
    minor_units integer CHECK (minor_units IS NULL OR minor_units BETWEEN 0 AND 4),
    name text NOT NULL,
    status text NOT NULL CHECK (status IN ('active', 'historic', 'special')),
    withdrawn text,
    CHECK ((status = 'historic') = (withdrawn IS NOT NULL))
);

-- Billing meters. v1 rows mirror the frozen pricebook enum; vnext_proposed
-- rows are usable only once a contract version accepts them.
CREATE TABLE rate_meter (
    id text PRIMARY KEY,
    quantity_kind text NOT NULL CHECK (quantity_kind IN
        ('tokens', 'requests', 'time', 'storage', 'data_transfer',
         'seats', 'license', 'one_time', 'runs')),
    unit_label text NOT NULL,
    contract_status text NOT NULL CHECK (contract_status IN
        ('v1', 'vnext_proposed', 'vnext_accepted', 'deprecated')),
    transfer_direction text CHECK (transfer_direction IN ('egress', 'ingress')),
    transfer_scope text CHECK (transfer_scope IN ('internet', 'inter_region', 'intra_region')),
    description text NOT NULL,
    CHECK ((quantity_kind = 'data_transfer') = (transfer_direction IS NOT NULL)),
    CHECK ((transfer_direction IS NULL) = (transfer_scope IS NULL))
);

-- Crosswalk from raw v1 strings to registry rows. scope_key is the scoping
-- organization for region values and '' otherwise. resolved_id points into
-- the table named by registry; tests check those references.
CREATE TABLE legacy_value_mapping (
    registry text NOT NULL CHECK (registry IN
        ('organization', 'license', 'region', 'currency', 'rate_meter')),
    source_field text NOT NULL,
    raw_value text NOT NULL,
    scope_key text NOT NULL DEFAULT '',
    resolution text NOT NULL CHECK (resolution IN
        ('resolved', 'resolved_alias', 'unknown', 'unrecognized', 'invalid',
         'unscoped', 'fictional_fixture', 'historic', 'special_code', 'vnext_only')),
    resolved_id text,
    reason text NOT NULL,
    PRIMARY KEY (registry, source_field, raw_value, scope_key),
    CHECK ((resolution IN ('resolved', 'resolved_alias', 'historic', 'special_code', 'vnext_only'))
           = (resolved_id IS NOT NULL))
);

CREATE INDEX organization_alias_org_idx ON organization_alias (organization_id);
CREATE INDEX catalog_organization_link_org_idx ON catalog_organization_link (organization_id, role);
CREATE INDEX region_scope_idx ON region (scope_organization_id);
CREATE INDEX legacy_value_mapping_resolution_idx ON legacy_value_mapping (registry, resolution);
