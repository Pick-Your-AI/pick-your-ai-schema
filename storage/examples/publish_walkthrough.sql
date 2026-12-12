-- Publication walkthrough (fictional data). Run against a database loaded
-- with the v1 reference DDL and storage/sql/010..040, for example:
--   psql -v ON_ERROR_STOP=1 -f storage/examples/publish_walkthrough.sql
-- The smoke tests run this file in a throwaway database.

-- 1. Author two items item by item.
INSERT INTO catalog_store.items (id, kind) VALUES
    ('cat.model_provider.walk', 'model_provider'),
    ('cat.model.walk', 'model');

INSERT INTO catalog_store.item_versions
    (item_id, version, tier, name, status, billing_class, spec, tags, updated_at)
VALUES
    ('cat.model_provider.walk', '2026.12', 'T1', 'FICTIONAL Provider', 'active', 'metered',
     '{"supported_auth": ["api_key"]}', NULL, '2026-12-01T00:00:00Z'),
    ('cat.model.walk', '2026.12', 'T1', 'FICTIONAL Model', 'preview', 'metered',
     '{"provider_ref": "cat.model_provider.walk", "model_type": "generative",
       "modalities_in": ["text"], "modalities_out": ["text"], "context_window_tokens": 32768}',
     ARRAY['fictional', 'walkthrough'], '2026-12-01T00:00:00Z');

INSERT INTO catalog_store.evidence (item_id, version, ordinal, checked_at, verification_status, notes)
VALUES
    ('cat.model_provider.walk', '2026.12', 1, '2026-12-01T00:00:00Z', 'user_supplied', 'FICTIONAL.'),
    ('cat.model.walk', '2026.12', 1, '2026-12-01T00:00:00Z', 'user_supplied', 'FICTIONAL.');

INSERT INTO catalog_store.item_links (from_item_id, from_version, link_type, to_item_id)
VALUES ('cat.model.walk', '2026.12', 'provided_by', 'cat.model_provider.walk');

-- 2. Query item by item (impossible per item in the v1 JSONB-only table).
SELECT v.item_id, v.name
FROM catalog_store.item_versions v
WHERE v.spec @> '{"model_type": "generative"}' AND 'fictional' = ANY (v.tags);

-- 3. Publish an immutable v1 snapshot from exact versions.
SELECT catalog_store.publish_v1_catalog_snapshot(
    'catalog.walk.1', 1, '2026-12-01T00:00:00Z',
    '[{"id": "cat.model_provider.walk", "version": "2026.12"},
      {"id": "cat.model.walk", "version": "2026.12"}]');

-- 4. A price rate for the published model version, then a pricebook bound
--    to that snapshot.
INSERT INTO catalog_store.price_rates
    (id, rate_revision, catalog_item_id, catalog_item_version, meter, amount, currency,
     valid_from, provenance_checked_at, provenance_verification_status, provenance_notes, price_type)
VALUES ('rate.model.walk.input', 1, 'cat.model.walk', '2026.12', 'input_tokens_1m', '0.250', 'USD',
        '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z', 'estimated', 'FICTIONAL, not a quote.', 'estimate');

SELECT catalog_store.publish_v1_pricebook(
    'prices.walk.1', 1, '2026-12-01T00:00:00Z',
    '[{"id": "rate.model.walk.input", "revision": 1}]', 'catalog.walk.1');

-- 5. Change: a new model version, published as a new snapshot. The first
--    snapshot's stored bytes do not change.
INSERT INTO catalog_store.item_versions
    (item_id, version, tier, name, status, billing_class, spec, tags, updated_at)
SELECT item_id, '2027.01', tier, name, 'active', billing_class,
       spec || '{"context_window_tokens": 65536}', tags, '2027-01-02T00:00:00Z'
FROM catalog_store.item_versions WHERE item_id = 'cat.model.walk' AND version = '2026.12';
INSERT INTO catalog_store.evidence (item_id, version, ordinal, checked_at, verification_status, notes)
VALUES ('cat.model.walk', '2027.01', 1, '2027-01-02T00:00:00Z', 'user_supplied', 'FICTIONAL.');

SELECT catalog_store.publish_v1_catalog_snapshot(
    'catalog.walk.2', 2, '2027-01-02T00:00:00Z',
    '[{"id": "cat.model_provider.walk", "version": "2026.12"},
      {"id": "cat.model.walk", "version": "2027.01"}]');

-- 6. Readback and history.
SELECT snapshot_id, catalog_store.verify_v1_catalog_snapshot(snapshot_id) AS verified, body_jsonb_sha256
FROM catalog_store.snapshot_publications ORDER BY snapshot_id;

-- Exact bytes to serve for snapshot 1 and their digest (stored at publication,
-- never re-serialized).
SELECT origin, wire_sha256, octet_length(wire_bytes) AS bytes
FROM catalog_store.wire_artifact('catalog_snapshot', 'catalog.walk.1', '1');
SELECT catalog_store.verify_wire_artifacts('catalog_snapshot', 'catalog.walk.1', '1') AS wire_verified;

SELECT item_id, version, snapshot_id
FROM catalog_store.item_version_publications
WHERE item_id = 'cat.model.walk' ORDER BY snapshot_id;

SELECT body #> '{items,1,spec,context_window_tokens}' AS walk1_context
FROM ai_builder.catalog_snapshots WHERE id = 'catalog.walk.1';

SELECT 'walkthrough ok';
