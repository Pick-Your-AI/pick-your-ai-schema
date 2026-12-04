-- Pick Your AI catalog storage: DRAFT for review (internal-discussion #41).
-- File 090 (optional): least-privilege group roles, following the v1 SQL
-- guidance "grant application roles INSERT and SELECT (not UPDATE or DELETE)
-- on revision/quote/ruleset tables". Role names are placeholders for review;
-- deployments map them to real login roles. Roles are cluster-wide objects.

DO $$
DECLARE
    r text;
BEGIN
    FOREACH r IN ARRAY ARRAY['catalog_store_reader', 'catalog_store_editor', 'catalog_store_publisher'] LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
            EXECUTE format('CREATE ROLE %I NOLOGIN', r);
        END IF;
    END LOOP;
END
$$;

REVOKE ALL ON SCHEMA catalog_store FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA catalog_store FROM PUBLIC;
REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA catalog_store FROM PUBLIC;

GRANT USAGE ON SCHEMA catalog_store
    TO catalog_store_reader, catalog_store_editor, catalog_store_publisher;
GRANT SELECT ON ALL TABLES IN SCHEMA catalog_store
    TO catalog_store_reader, catalog_store_editor, catalog_store_publisher;

-- Projections, normalizers and helpers are read-only; anyone with schema
-- access may call them.
GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA catalog_store
    TO catalog_store_reader, catalog_store_editor, catalog_store_publisher;
REVOKE EXECUTE ON FUNCTION
    catalog_store.publish_v1_catalog_snapshot(text, bigint, timestamptz, jsonb),
    catalog_store.publish_v1_pricebook(text, bigint, timestamptz, jsonb, text),
    catalog_store.publish_v1_ruleset(text, text, timestamptz, jsonb),
    catalog_store.publish_v1_dependency_graph(text, bigint, jsonb),
    catalog_store.adopt_v1_catalog_snapshot(text, bytea, text)
    FROM catalog_store_reader, catalog_store_editor;
REVOKE EXECUTE ON FUNCTION
    catalog_store.import_v1_item(jsonb),
    catalog_store.import_v1_catalog_snapshot(jsonb),
    catalog_store.import_v1_pricebook(jsonb),
    catalog_store.import_v1_ruleset(jsonb),
    catalog_store.import_v1_dependency_graph(jsonb),
    catalog_store.record_wire_artifact(text, text, text, text, bytea)
    FROM catalog_store_reader, catalog_store_editor;

-- Editors change authoring rows. Triggers still refuse changes to published
-- rows; registries are changed by migrations, not by editors.
GRANT INSERT, UPDATE, DELETE ON
    catalog_store.items, catalog_store.item_versions, catalog_store.evidence,
    catalog_store.item_links, catalog_store.price_rates, catalog_store.rules,
    catalog_store.rule_affected_kinds, catalog_store.dependency_edges,
    catalog_store.sources
    TO catalog_store_editor;

-- Publishers append publication records and v1 documents; never UPDATE or
-- DELETE.
GRANT INSERT ON
    catalog_store.snapshot_publications, catalog_store.snapshot_members,
    catalog_store.pricebook_publications, catalog_store.pricebook_members,
    catalog_store.ruleset_publications, catalog_store.ruleset_members,
    catalog_store.graph_publications, catalog_store.graph_members,
    catalog_store.wire_artifacts
    TO catalog_store_publisher;
GRANT USAGE ON SCHEMA ai_builder TO catalog_store_publisher;
GRANT SELECT, INSERT ON
    ai_builder.catalog_snapshots, ai_builder.pricebooks,
    ai_builder.rulesets, ai_builder.dependency_graphs
    TO catalog_store_publisher;
