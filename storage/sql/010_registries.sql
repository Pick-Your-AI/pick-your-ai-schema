-- Pick Your AI catalog storage: DRAFT for review (internal-discussion #41).
-- Status: proposed, not adopted. PostgreSQL 15+.
--
-- Load order: the frozen v1 reference DDL (schema ai_builder) first, then
-- 010, 020, 030, 040 from this directory, and 090 optionally. The draft adds a
-- separate schema, catalog_store, and never alters ai_builder objects.
--
-- File 010: registries (controlled vocabularies the other tables point at).

CREATE SCHEMA IF NOT EXISTS catalog_store;

COMMENT ON SCHEMA catalog_store IS
    'DRAFT (#41): normalized catalog authoring tables. Immutable v1 documents '
    'are published from them into ai_builder.* tables. Not an adopted design.';

-- Contract versions a stored row can be projected into. Only the frozen v1
-- package exists today; a vNext contract (research #40) adds a row.
CREATE TABLE catalog_store.contract_versions (
    id text PRIMARY KEY,
    package text NOT NULL,
    version text NOT NULL,
    frozen boolean NOT NULL,
    UNIQUE (package, version)
);

INSERT INTO catalog_store.contract_versions (id, package, version, frozen)
VALUES ('ai-builder-contract-v1@1.0.0', 'ai-builder-contract-v1', '1.0.0', true);

-- Component kind registry. The 29 v1 kinds are seeded from
-- contracts/v1/schemas/catalog-item.schema.json. A new kind (for example the
-- model family/release/artifact split in #43) is registered against a vNext
-- contract version and is then refused by every v1 projection.
CREATE TABLE catalog_store.kind_registry (
    kind text PRIMARY KEY CHECK (kind ~ '^[a-z][a-z0-9_]{1,63}$'),
    introduced_in text NOT NULL REFERENCES catalog_store.contract_versions (id),
    description text
);

INSERT INTO catalog_store.kind_registry (kind, introduced_in)
SELECT k, 'ai-builder-contract-v1@1.0.0'
FROM unnest(ARRAY[
    'workload', 'deployment_mode', 'model_provider', 'model', 'context_policy',
    'hosting_platform', 'accelerator', 'compute_profile', 'inference_engine',
    'storage', 'data_source', 'knowledge_base', 'embedding_model',
    'vector_database', 'rag_pipeline', 'agent_framework', 'tool', 'mcp_server',
    'memory_store', 'integration', 'training_framework', 'training_compute',
    'training_dataset', 'fine_tuned_model', 'guardrail', 'evaluation_suite',
    'deployment_target', 'monitoring_stack', 'cost_policy'
]) AS k;

-- Source registry. v1 provenance carries only an optional source_uri, so a
-- source row is optional for every evidence row. Source-use rights stay with
-- the pipeline and research authorities (pipeline D-003); this table does not
-- record or imply any permission. Extension point for #42: an organization
-- reference is added here once that entity exists.
CREATE TABLE catalog_store.sources (
    id text PRIMARY KEY CHECK (id ~ '^[a-z][a-z0-9._:-]{2,119}$'),
    display_name text NOT NULL CHECK (char_length(display_name) BETWEEN 1 AND 180),
    homepage_uri text,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- Typed item-to-item link vocabulary. Links are vNext-only data: no v1
-- document carries them. from_kind/to_kind NULL means "any kind".
CREATE TABLE catalog_store.link_types (
    link_type text PRIMARY KEY CHECK (link_type ~ '^[a-z][a-z0-9_]{1,63}$'),
    from_kind text REFERENCES catalog_store.kind_registry (kind),
    to_kind text REFERENCES catalog_store.kind_registry (kind),
    description text NOT NULL
);

-- Mirrors v1 spec_model.provider_ref ("Reference to catalog kind
-- model_provider") as a queryable edge. The v1 spec field stays the
-- authoritative wire value.
INSERT INTO catalog_store.link_types (link_type, from_kind, to_kind, description)
VALUES ('provided_by', 'model', 'model_provider',
        'Model is offered by a model provider (mirrors v1 spec.provider_ref).');

-- Helpers shared by later files.

-- True when a text array has no NULL elements and no duplicates
-- (v1 "uniqueItems": true).
CREATE FUNCTION catalog_store.text_array_is_set(a text[])
RETURNS boolean
LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE
AS $$
    SELECT array_position(a, NULL) IS NULL
       AND cardinality(a) = (SELECT count(DISTINCT x) FROM unnest(a) AS x)
$$;

-- Drop keys whose value is JSON null, top level only. Used so optional v1
-- fields that are absent in storage are absent (not null) in the document.
-- Nested values, such as spec, are left untouched.
CREATE FUNCTION catalog_store.jsonb_drop_null_keys(obj jsonb)
RETURNS jsonb
LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE
AS $$
    SELECT coalesce(jsonb_object_agg(key, value), '{}'::jsonb)
    FROM jsonb_each(obj)
    WHERE jsonb_typeof(value) <> 'null'
$$;

-- Render a timestamp as RFC 3339 UTC with a trailing Z. Fractional seconds
-- appear only when non-zero, with trailing zeros removed. This normalizes
-- offsets: '2026-10-16T11:00:00+02:00' is published as '2026-10-16T09:00:00Z'.
CREATE FUNCTION catalog_store.v1_timestamp(ts timestamptz)
RETURNS text
LANGUAGE sql STABLE STRICT PARALLEL SAFE
AS $$
    SELECT to_char(ts AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS')
        || CASE
               WHEN extract(microseconds FROM ts)::bigint % 1000000 = 0 THEN ''
               ELSE '.' || rtrim(to_char(ts AT TIME ZONE 'UTC', 'US'), '0')
           END
        || 'Z'
$$;

-- Immutability guards.

-- Unconditional: publication records never change.
CREATE FUNCTION catalog_store.forbid_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'catalog_store: % on %.% is not allowed; publication records are immutable',
        TG_OP, TG_TABLE_SCHEMA, TG_TABLE_NAME
        USING ERRCODE = 'restrict_violation';
END
$$;

-- Conditional: an authoring row may change only while no publication
-- references it. Trigger arguments:
--   0 member table in catalog_store, 1 row key column, 2 row revision column,
--   3 member key column, 4 member revision column.
-- Every guarded write takes a shared transaction advisory lock; publishers take
-- the exclusive form of the same lock, so a publish never interleaves with an
-- edit of the rows it reads (see DECISION.md, "Concurrency").
CREATE FUNCTION catalog_store.guard_published()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    probe jsonb;
    is_published boolean;
BEGIN
    PERFORM pg_advisory_xact_lock_shared(41, 1);
    FOR probe IN
        SELECT r FROM (VALUES
            (CASE WHEN TG_OP IN ('UPDATE', 'DELETE') THEN to_jsonb(OLD) END),
            (CASE WHEN TG_OP IN ('INSERT', 'UPDATE') THEN to_jsonb(NEW) END)
        ) AS v (r)
        WHERE r IS NOT NULL
    LOOP
        EXECUTE format(
            'SELECT EXISTS (SELECT 1 FROM catalog_store.%I WHERE %I = $1 AND %I::text = $2)',
            TG_ARGV[0], TG_ARGV[3], TG_ARGV[4])
        INTO is_published
        USING probe ->> TG_ARGV[1], probe ->> TG_ARGV[2];
        IF is_published THEN
            RAISE EXCEPTION 'catalog_store: % on %.% refused; % % is published in %',
                TG_OP, TG_TABLE_SCHEMA, TG_TABLE_NAME,
                probe ->> TG_ARGV[1], probe ->> TG_ARGV[2], TG_ARGV[0]
                USING ERRCODE = 'restrict_violation',
                      HINT = 'Create a new version or revision instead.';
        END IF;
    END LOOP;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END
$$;
