-- OPTIONAL binding of the registries to the normalized catalog storage draft
-- (the normalized storage proposal in catalog_store). Apply only when both exist:
--   registries 0001-0003 in schema pya_registry, and catalog_store 010-030.
-- Live v1 storage has only JSON snapshots (ai_builder.*); without catalog_store
-- the registries stay standalone and this file is not applied.
--
-- Changes only pya_registry objects. catalog_store tables are not altered.
-- Foreign keys are added NOT VALID: they bind every new row immediately,
-- while rows backfilled from public research before the matching item
-- versions were loaded are reported (pya_registry.unbound_catalog_refs)
-- instead of blocking the migration. Run VALIDATE CONSTRAINT once that view
-- is empty.

-- 1. Exact (item_id, version) binding for license assertions.
ALTER TABLE pya_registry.catalog_license_assertion
    ADD CONSTRAINT catalog_license_assertion_item_version_fk
    FOREIGN KEY (catalog_item_id, catalog_item_version)
    REFERENCES catalog_store.item_versions (item_id, version)
    NOT VALID;

-- 2. Identity-level binding for organization links (not version-specific).
ALTER TABLE pya_registry.catalog_organization_link
    ADD CONSTRAINT catalog_organization_link_item_fk
    FOREIGN KEY (catalog_item_id)
    REFERENCES catalog_store.items (id)
    NOT VALID;

-- 3. Rows that still lack a catalog_store target.
CREATE VIEW pya_registry.unbound_catalog_refs AS
SELECT 'catalog_license_assertion' AS source_table, a.catalog_item_id, a.catalog_item_version
FROM pya_registry.catalog_license_assertion a
WHERE NOT EXISTS (SELECT 1 FROM catalog_store.item_versions v
                  WHERE v.item_id = a.catalog_item_id AND v.version = a.catalog_item_version)
UNION ALL
SELECT DISTINCT 'catalog_organization_link', l.catalog_item_id, NULL
FROM pya_registry.catalog_organization_link l
WHERE NOT EXISTS (SELECT 1 FROM catalog_store.items i WHERE i.id = l.catalog_item_id);

-- 4. Read-only resolution of stored price rates against the registries.
-- Region codes are scoped by the item's infrastructure host, else operator.
-- NULL region stays 'absent' (the rate states no region), never a guess.
CREATE VIEW pya_registry.price_rate_resolution AS
WITH scope AS (
    SELECT catalog_item_id,
           coalesce(max(organization_id) FILTER (WHERE role = 'infrastructure_host'),
                    max(organization_id) FILTER (WHERE role = 'operator')) AS scope_organization_id
    FROM pya_registry.catalog_organization_link
    GROUP BY catalog_item_id
)
SELECT r.id AS rate_id, r.rate_revision, r.catalog_item_id, r.catalog_item_version,
       r.meter, m.contract_status AS meter_status,
       r.currency, c.status AS currency_status,
       r.region, s.scope_organization_id, g.id AS region_id,
       CASE WHEN r.region IS NULL THEN 'absent'
            WHEN g.id IS NOT NULL THEN 'resolved'
            WHEN s.scope_organization_id IS NULL THEN 'unscoped'
            ELSE 'unrecognized' END AS region_resolution
FROM catalog_store.price_rates r
LEFT JOIN pya_registry.rate_meter m ON m.id = r.meter
LEFT JOIN pya_registry.currency c ON c.code = r.currency
LEFT JOIN scope s ON s.catalog_item_id = r.catalog_item_id
LEFT JOIN pya_registry.region g
       ON g.scope_organization_id = s.scope_organization_id AND g.provider_code = r.region;

-- Not done here (needs the #41 owner and a vNext contract decision):
-- catalog_store.price_rates.meter has a CHECK listing the 13 v1 meters, so
-- egress_* rates cannot be stored until that CHECK is replaced by
-- REFERENCES pya_registry.rate_meter (id) for vNext rows; likewise currency
-- REFERENCES pya_registry.currency (code) and a region_id column
-- REFERENCES pya_registry.region (id) next to the raw region text.
