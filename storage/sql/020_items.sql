-- Pick Your AI catalog storage: DRAFT for review (internal-discussion #41).
-- File 020: items, item versions, evidence and item links.

-- Stable identity. id follows the v1 common id pattern. kind is part of the
-- identity and never changes; a different kind is a different item.
CREATE TABLE catalog_store.items (
    id text PRIMARY KEY CHECK (id ~ '^[a-z][a-z0-9._:-]{2,119}$'),
    kind text NOT NULL REFERENCES catalog_store.kind_registry (kind),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX items_kind_idx ON catalog_store.items (kind);

CREATE FUNCTION catalog_store.forbid_identity_change()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF NEW.id IS DISTINCT FROM OLD.id OR NEW.kind IS DISTINCT FROM OLD.kind THEN
        RAISE EXCEPTION 'catalog_store: item id and kind are immutable (%)', OLD.id
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END
$$;

CREATE TRIGGER items_identity_immutable
    BEFORE UPDATE ON catalog_store.items
    FOR EACH ROW EXECUTE FUNCTION catalog_store.forbid_identity_change();

-- One row per (item, version string). Columns mirror the v1 CatalogItem
-- top-level fields. spec stays JSONB because its shape depends on kind (29
-- spec definitions in v1); hot spec fields can be promoted to typed tables or
-- expression indexes later without changing the published documents.
-- NULL means "field absent" for optional v1 fields; an empty array is kept
-- distinct from an absent one.
CREATE TABLE catalog_store.item_versions (
    item_id text NOT NULL REFERENCES catalog_store.items (id),
    version text NOT NULL CHECK (char_length(version) >= 1),
    schema_version text NOT NULL DEFAULT '1.0.0' CHECK (schema_version = '1.0.0'),
    tier text NOT NULL CHECK (tier IN ('T0', 'T1', 'T2', 'T3', 'T4', 'T5', 'T6')),
    name text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 180),
    status text NOT NULL CHECK (status IN ('active', 'preview', 'deprecated', 'retired')),
    billing_class text NOT NULL CHECK (billing_class IN ('free', 'included', 'metered', 'unknown')),
    spec jsonb NOT NULL CHECK (jsonb_typeof(spec) = 'object'),
    description text,
    tags text[] CHECK (tags IS NULL OR catalog_store.text_array_is_set(tags)),
    license jsonb CHECK (license IS NULL OR jsonb_typeof(license) = 'object'),
    extensions jsonb CHECK (extensions IS NULL OR jsonb_typeof(extensions) = 'object'),
    updated_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (item_id, version)
);

-- Search paths the JSONB snapshot table cannot offer item by item.
CREATE INDEX item_versions_tier_status_idx ON catalog_store.item_versions (tier, status);
CREATE INDEX item_versions_name_idx ON catalog_store.item_versions (lower(name));
CREATE INDEX item_versions_tags_gin ON catalog_store.item_versions USING gin (tags);
CREATE INDEX item_versions_spec_gin ON catalog_store.item_versions USING gin (spec jsonb_path_ops);

CREATE TRIGGER item_versions_guard_published
    BEFORE UPDATE OR DELETE ON catalog_store.item_versions
    FOR EACH ROW EXECUTE FUNCTION catalog_store.guard_published(
        'snapshot_members', 'item_id', 'version', 'item_id', 'version');

-- v1 provenance entries, one row each, ordered as in the document. A row may
-- point at the source registry; v1 itself only has source_uri.
CREATE TABLE catalog_store.evidence (
    item_id text NOT NULL,
    version text NOT NULL,
    ordinal integer NOT NULL CHECK (ordinal >= 1),
    source_id text REFERENCES catalog_store.sources (id),
    source_uri text,
    checked_at timestamptz NOT NULL,
    verification_status text NOT NULL
        CHECK (verification_status IN ('verified', 'user_supplied', 'estimated', 'unverified')),
    notes text,
    PRIMARY KEY (item_id, version, ordinal),
    FOREIGN KEY (item_id, version) REFERENCES catalog_store.item_versions (item_id, version)
);

CREATE INDEX evidence_source_idx ON catalog_store.evidence (source_id) WHERE source_id IS NOT NULL;
CREATE INDEX evidence_status_idx ON catalog_store.evidence (verification_status, checked_at);

CREATE TRIGGER evidence_guard_published
    BEFORE INSERT OR UPDATE OR DELETE ON catalog_store.evidence
    FOR EACH ROW EXECUTE FUNCTION catalog_store.guard_published(
        'snapshot_members', 'item_id', 'version', 'item_id', 'version');

-- Typed edges between items (vNext only; not in any v1 document). to_version
-- NULL means the link is not pinned to one version of the target.
CREATE TABLE catalog_store.item_links (
    from_item_id text NOT NULL,
    from_version text NOT NULL,
    link_type text NOT NULL REFERENCES catalog_store.link_types (link_type),
    to_item_id text NOT NULL REFERENCES catalog_store.items (id),
    to_version text,
    PRIMARY KEY (from_item_id, from_version, link_type, to_item_id),
    FOREIGN KEY (from_item_id, from_version)
        REFERENCES catalog_store.item_versions (item_id, version),
    FOREIGN KEY (to_item_id, to_version)
        REFERENCES catalog_store.item_versions (item_id, version)
);

CREATE INDEX item_links_target_idx ON catalog_store.item_links (to_item_id, link_type);

CREATE FUNCTION catalog_store.check_link_kinds()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    lt catalog_store.link_types%ROWTYPE;
    src_kind text;
    dst_kind text;
BEGIN
    SELECT * INTO lt FROM catalog_store.link_types WHERE link_type = NEW.link_type;
    SELECT kind INTO src_kind FROM catalog_store.items WHERE id = NEW.from_item_id;
    SELECT kind INTO dst_kind FROM catalog_store.items WHERE id = NEW.to_item_id;
    IF (lt.from_kind IS NOT NULL AND lt.from_kind IS DISTINCT FROM src_kind)
       OR (lt.to_kind IS NOT NULL AND lt.to_kind IS DISTINCT FROM dst_kind) THEN
        RAISE EXCEPTION 'catalog_store: link % expects % -> %, got % -> %',
            NEW.link_type, coalesce(lt.from_kind, 'any'), coalesce(lt.to_kind, 'any'),
            src_kind, dst_kind
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;

CREATE TRIGGER item_links_kinds
    BEFORE INSERT OR UPDATE ON catalog_store.item_links
    FOR EACH ROW EXECUTE FUNCTION catalog_store.check_link_kinds();

CREATE TRIGGER item_links_guard_published
    BEFORE INSERT OR UPDATE OR DELETE ON catalog_store.item_links
    FOR EACH ROW EXECUTE FUNCTION catalog_store.guard_published(
        'snapshot_members', 'from_item_id', 'from_version', 'item_id', 'version');
