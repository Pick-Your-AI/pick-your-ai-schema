-- Model hierarchy vNext proposal: family -> release -> artifact, plus offering
-- and inference-engine support joins. PostgreSQL 15+. PROPOSAL ONLY.
--
-- Additive: creates its own schema and touches nothing in the frozen research
-- contracts/v1 reference persistence (schema ai_builder). See ../README.md for
-- semantics, the v1 backward mapping and the decisions still open (#40/#41/#42).
--
-- Portability note: apart from CREATE SCHEMA / SET, this file sticks to SQL that
-- SQLite also executes, so the offline test suite can exercise every table,
-- constraint and view. No regex CHECKs, arrays, identity columns or jsonb
-- operators. jsonb columns hold JSON arrays/objects written by the loader.
-- Statement separators must stay at line ends; comments contain no separators.
--
-- NULL in a fact column means "no assertion" (absent or unknown). It never
-- means false, zero, unsupported or "not applicable".

CREATE SCHEMA IF NOT EXISTS model_hierarchy;
SET search_path TO model_hierarchy;

-- A discovery grouping chosen by a publisher (for example a named model series).
-- Never used to pin reproducibility; releases may stay unattached until a
-- source establishes membership (crosswalk profile family_unresolved).
CREATE TABLE model_family (
    family_id      text PRIMARY KEY CHECK (length(family_id) BETWEEN 3 AND 160),
    display_name   text NOT NULL CHECK (length(display_name) BETWEEN 1 AND 180),
    publisher_ref  text,
    description    text,
    provenance     jsonb NOT NULL DEFAULT '[]'
);

-- One exact publisher release: an immutable weights revision or a fixed API
-- snapshot. Capability columns are publisher-declared release defaults; an
-- offering can carry route-scoped overrides (model_offering.spec_overrides).
CREATE TABLE model_release (
    release_id              text PRIMARY KEY CHECK (length(release_id) BETWEEN 3 AND 160),
    family_id               text REFERENCES model_family (family_id),
    display_name            text NOT NULL CHECK (length(display_name) BETWEEN 1 AND 180),
    version                 text NOT NULL CHECK (length(version) >= 1),
    publisher_ref           text,
    publisher_model_id      text,
    source_revision         text,
    derived_from_release_id text REFERENCES model_release (release_id),
    status                  text CHECK (status IN ('active', 'preview', 'deprecated', 'retired')),
    model_type              text CHECK (model_type IN ('generative', 'multimodal', 'reranker', 'embedding')),
    modalities_in           jsonb,
    modalities_out          jsonb,
    context_window_tokens   bigint CHECK (context_window_tokens > 0),
    max_output_tokens       bigint CHECK (max_output_tokens > 0),
    supports_tool_calling   boolean,
    supports_json_schema    boolean,
    supports_fine_tuning    boolean,
    access_modes            jsonb,
    weight_access           text CHECK (weight_access IN ('open', 'restricted', 'none')),
    declared_formats        jsonb,
    declared_precisions     jsonb,
    min_weights_vram_gb     numeric CHECK (min_weights_vram_gb >= 0),
    license_spdx            text,
    license_ref             text,
    description             text,
    provenance              jsonb NOT NULL DEFAULT '[]',
    updated_at              timestamptz,
    CHECK (derived_from_release_id IS NULL OR derived_from_release_id <> release_id)
);

-- One downloadable distribution of a release: a set of files at one immutable
-- repository revision in one format/quantization. A converted or quantized
-- artifact is its own row; it is never relabelled as the original checkpoint.
CREATE TABLE model_artifact (
    artifact_id          text PRIMARY KEY CHECK (length(artifact_id) BETWEEN 3 AND 160),
    release_id           text NOT NULL REFERENCES model_release (release_id),
    parent_artifact_id   text REFERENCES model_artifact (artifact_id),
    derivation           text NOT NULL CHECK (derivation IN ('original', 'converted', 'quantized', 'merged', 'adapter')),
    lineage_evidence     text NOT NULL CHECK (lineage_evidence IN ('publisher', 'distributor_declared', 'independently_verified', 'unknown')),
    distributor_ref      text,
    repository_uri       text,
    repository_revision  text,
    format               text NOT NULL CHECK (format IN ('safetensors', 'gguf', 'onnx', 'pytorch', 'other')),
    quantization         text,
    v1_precision         text CHECK (v1_precision IN ('fp32', 'tf32', 'bf16', 'fp16', 'fp8', 'int8', 'int4')),
    license_spdx         text,
    total_bytes          bigint CHECK (total_bytes >= 0),
    provenance           jsonb NOT NULL DEFAULT '[]',
    UNIQUE (artifact_id, release_id),
    CHECK (derivation <> 'original' OR parent_artifact_id IS NULL),
    CHECK (derivation <> 'original' OR lineage_evidence = 'publisher'),
    CHECK (parent_artifact_id IS NULL OR parent_artifact_id <> artifact_id)
);

-- Files that make up an artifact. sha256 is filled only where an exact digest
-- was observed or published; a repository/document revision is never a file hash.
CREATE TABLE model_artifact_file (
    artifact_id  text NOT NULL REFERENCES model_artifact (artifact_id),
    path         text NOT NULL CHECK (length(path) BETWEEN 1 AND 512),
    role         text NOT NULL CHECK (role IN ('weights', 'weights_index', 'config', 'tokenizer', 'license', 'readme', 'other')),
    size_bytes   bigint CHECK (size_bytes >= 0),
    sha256       text CHECK (sha256 IS NULL OR (length(sha256) = 64 AND ltrim(sha256, '0123456789abcdef') = '')),
    hash_source  text CHECK (hash_source IN ('local_observation', 'publisher_metadata', 'local_and_publisher')),
    source_uri   text,
    PRIMARY KEY (artifact_id, path),
    CHECK ((sha256 IS NULL AND hash_source IS NULL) OR (sha256 IS NOT NULL AND hash_source IS NOT NULL))
);

-- A provider route that serves or distributes a release. One frozen-v1
-- `model` CatalogItem corresponds to exactly one row here (v1_catalog_id).
-- provider_ref / offering_ref stay plain text until #42 lands provider and
-- provider-offering tables; then they become foreign keys.
CREATE TABLE model_offering (
    offering_link_id  text PRIMARY KEY CHECK (length(offering_link_id) BETWEEN 3 AND 160),
    release_id        text NOT NULL REFERENCES model_release (release_id),
    artifact_id       text,
    provider_ref      text NOT NULL CHECK (length(provider_ref) >= 1),
    offering_ref      text,
    display_name      text,
    api_selector      text,
    selector_kind     text NOT NULL CHECK (selector_kind IN ('pinned_snapshot', 'rolling_alias', 'not_applicable', 'unknown')),
    access_mode       text NOT NULL CHECK (access_mode IN ('api', 'weights', 'unknown')),
    region            text,
    status            text CHECK (status IN ('active', 'preview', 'deprecated', 'retired')),
    capability_basis  text NOT NULL CHECK (capability_basis IN ('offering_evidence', 'release_default', 'unknown')),
    spec_overrides    jsonb NOT NULL DEFAULT '{}',
    origin            text NOT NULL CHECK (origin IN ('curated', 'v1_import')),
    v1_catalog_id     text UNIQUE,
    v1_carry          jsonb NOT NULL DEFAULT '{}',
    provenance        jsonb NOT NULL DEFAULT '[]',
    updated_at        timestamptz,
    FOREIGN KEY (artifact_id, release_id) REFERENCES model_artifact (artifact_id, release_id),
    CHECK (api_selector IS NOT NULL OR selector_kind IN ('not_applicable', 'unknown'))
);

-- Format coverage of one inference-engine release, projected from the v1
-- inference_engine item (spec.model_formats). list_complete is TRUE only when a
-- reviewed source establishes the list as complete; omission from an unmarked
-- list is unknown, not unsupported.
CREATE TABLE engine_format_list (
    engine_ref      text NOT NULL,
    engine_version  text NOT NULL,
    list_complete   boolean NOT NULL,
    source_uri      text,
    PRIMARY KEY (engine_ref, engine_version)
);

CREATE TABLE engine_format (
    engine_ref      text NOT NULL,
    engine_version  text NOT NULL,
    format          text NOT NULL CHECK (format IN ('safetensors', 'gguf', 'onnx', 'pytorch', 'api_only', 'other')),
    PRIMARY KEY (engine_ref, engine_version, format),
    FOREIGN KEY (engine_ref, engine_version) REFERENCES engine_format_list (engine_ref, engine_version)
);

-- Explicit, evidenced support statements for an exact artifact on an exact
-- engine release. backend 'unscoped' means the statement is not backend-specific.
-- Absence of a row is unknown.
CREATE TABLE artifact_engine_support (
    artifact_id     text NOT NULL REFERENCES model_artifact (artifact_id),
    engine_ref      text NOT NULL,
    engine_version  text NOT NULL,
    backend         text NOT NULL CHECK (backend IN ('cuda', 'rocm', 'oneapi', 'metal', 'tpu', 'cpu', 'other', 'unscoped')),
    support         text NOT NULL CHECK (support IN ('supported', 'unsupported', 'unknown')),
    basis           text NOT NULL CHECK (basis IN ('documented', 'reproduced', 'conflicting_sources')),
    verification    text NOT NULL CHECK (verification IN ('not_verified', 'independently_reproduced')),
    source_uri      text NOT NULL,
    checked_at      timestamptz NOT NULL,
    notes           text,
    PRIMARY KEY (artifact_id, engine_ref, engine_version, backend),
    CHECK (basis <> 'reproduced' OR verification = 'independently_reproduced'),
    CHECK (basis <> 'conflicting_sources' OR support = 'unknown')
);

CREATE INDEX model_release_family_idx ON model_release (family_id);
CREATE INDEX model_artifact_release_idx ON model_artifact (release_id);
CREATE INDEX model_artifact_parent_idx ON model_artifact (parent_artifact_id);
CREATE INDEX model_offering_release_idx ON model_offering (release_id);
CREATE INDEX model_offering_provider_idx ON model_offering (provider_ref);

-- How strongly an artifact's bytes are pinned:
--   pinned_files     every listed file has an exact sha256
--   pinned_revision  an immutable repository revision is recorded
--   locator_only     only a locator or nothing
CREATE VIEW model_artifact_identity AS
SELECT a.artifact_id,
       a.release_id,
       CASE
           WHEN EXISTS (SELECT 1 FROM model_artifact_file f WHERE f.artifact_id = a.artifact_id)
            AND NOT EXISTS (SELECT 1 FROM model_artifact_file f
                            WHERE f.artifact_id = a.artifact_id AND f.sha256 IS NULL)
               THEN 'pinned_files'
           WHEN a.repository_revision IS NOT NULL THEN 'pinned_revision'
           ELSE 'locator_only'
       END AS identity_state,
       (SELECT count(*) FROM model_artifact_file f WHERE f.artifact_id = a.artifact_id) AS file_count,
       (SELECT count(*) FROM model_artifact_file f
         WHERE f.artifact_id = a.artifact_id AND f.sha256 IS NOT NULL) AS hashed_file_count
FROM model_artifact a;

-- Backend-unscoped support resolution for every artifact x known engine release.
-- Order: explicit unscoped statement; else format omitted from a complete list
-- (unsupported); else format listed (unknown: necessary, not sufficient);
-- else omitted from an unmarked list (unknown).
CREATE VIEW artifact_engine_resolution AS
SELECT a.artifact_id,
       l.engine_ref,
       l.engine_version,
       CASE
           WHEN s.support IS NOT NULL THEN s.support
           WHEN ef.format IS NULL AND l.list_complete THEN 'unsupported'
           ELSE 'unknown'
       END AS support,
       CASE
           WHEN s.support IS NOT NULL THEN 'explicit_' || s.basis
           WHEN ef.format IS NULL AND l.list_complete THEN 'complete_list_omission'
           WHEN ef.format IS NOT NULL THEN 'format_listed_only'
           ELSE 'unmarked_list_omission'
       END AS basis
FROM model_artifact a
CROSS JOIN engine_format_list l
LEFT JOIN engine_format ef
       ON ef.engine_ref = l.engine_ref AND ef.engine_version = l.engine_version AND ef.format = a.format
LEFT JOIN artifact_engine_support s
       ON s.artifact_id = a.artifact_id AND s.engine_ref = l.engine_ref
      AND s.engine_version = l.engine_version AND s.backend = 'unscoped';

-- Family -> release -> artifact -> offering walk for browsing and storage checks.
CREATE VIEW model_hierarchy_walk AS
SELECT r.family_id,
       r.release_id,
       a.artifact_id,
       o.offering_link_id,
       o.provider_ref,
       o.access_mode
FROM model_release r
LEFT JOIN model_artifact a ON a.release_id = r.release_id
LEFT JOIN model_offering o
       ON o.release_id = r.release_id AND (o.artifact_id IS NULL OR o.artifact_id = a.artifact_id);
