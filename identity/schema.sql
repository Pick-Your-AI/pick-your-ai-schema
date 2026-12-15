-- PROPOSAL for research #40 (vNext). Not adopted, not applied, not executed here.
-- Target: PostgreSQL 15+ (UNIQUE NULLS NOT DISTINCT). Frozen contracts/v1 and its
-- postgres_reference.sql are unchanged; these tables sit beside them.
--
-- Rules carried by the DDL:
--   * `id` is the only identity field. It matches identity/pya_identity.py
--     PYA_ID_BODY, is 3..120 characters, and is therefore also a valid v1 `id`.
--   * Versions never live inside `id`; (entity_id, version) is a v1 entity_ref.
--   * Legacy values are kept byte-for-byte as aliases and resolved by exact match.
--   * External identifiers never force equality: they are not unique across entities.
--   * Ids are never reused or renamed. A reviewed merge adds a redirect row.

CREATE SCHEMA IF NOT EXISTS pya_identity;

CREATE TABLE pya_identity.namespace (
    namespace   text PRIMARY KEY CHECK (namespace ~ '^[a-z][a-z0-9]*(?:[_-][a-z0-9]+)*$'),
    owner_repo  text NOT NULL,
    description text NOT NULL
);

CREATE TABLE pya_identity.entity (
    id          text PRIMARY KEY
                CHECK (char_length(id) BETWEEN 3 AND 120)
                CHECK (id ~ '^[a-z][a-z0-9]*(?:[_-][a-z0-9]+)*(?:\.[a-z0-9]+(?:[_-][a-z0-9]+)*)+$'),
    namespace   text NOT NULL REFERENCES pya_identity.namespace (namespace),
    kind        text NOT NULL,
    minted_at   timestamptz NOT NULL DEFAULT now(),
    retired_at  timestamptz,
    CHECK (split_part(id, '.', 1) = namespace),
    -- cat.<kind>.<slug>: the kind segment is fixed at mint time.
    CHECK (namespace <> 'cat' OR split_part(id, '.', 2) = kind)
);

CREATE TABLE pya_identity.entity_version (
    entity_id text NOT NULL REFERENCES pya_identity.entity (id),
    version   text NOT NULL CHECK (version ~ '^[!-~]{1,128}$'),
    PRIMARY KEY (entity_id, version)
);

-- Exact legacy spellings. `scheme` is a grammar key from identity/crosswalk.json,
-- so the same spelling in two schemes (e.g. a research slug and a hardware slug)
-- stays two rows that may point at two entities.
CREATE TABLE pya_identity.alias (
    scheme       text NOT NULL,
    value        text NOT NULL,
    state        text NOT NULL CHECK (state IN ('mapped', 'pending_review', 'not_identity')),
    rule         text NOT NULL,
    entity_id    text REFERENCES pya_identity.entity (id),
    version      text,
    source_repo  text NOT NULL,
    source_sha   text NOT NULL CHECK (source_sha ~ '^[0-9a-f]{40}$'),
    source_path  text NOT NULL,
    PRIMARY KEY (scheme, value),
    FOREIGN KEY (entity_id, version) REFERENCES pya_identity.entity_version (entity_id, version),
    CHECK ((state = 'mapped') = (entity_id IS NOT NULL)),
    CHECK (version IS NULL OR entity_id IS NOT NULL)
);
CREATE INDEX alias_entity_idx ON pya_identity.alias (entity_id, version);

CREATE TABLE pya_identity.external_identifier (
    entity_id  text NOT NULL REFERENCES pya_identity.entity (id),
    version    text,
    kind       text NOT NULL CHECK (kind IN ('doi', 'arxiv', 'hf_repo', 'api_selector', 'snapshot_name', 'host_id', 'url', 'other')),
    issuer     text NOT NULL,
    value      text NOT NULL,
    source_id  text,
    FOREIGN KEY (entity_id, version) REFERENCES pya_identity.entity_version (entity_id, version),
    UNIQUE NULLS NOT DISTINCT (entity_id, version, kind, issuer, value)
);
-- Deliberately not unique on (kind, issuer, value): a shared value is a review signal.
CREATE INDEX external_identifier_lookup_idx ON pya_identity.external_identifier (kind, issuer, value);

CREATE TABLE pya_identity.redirect (
    from_id     text PRIMARY KEY REFERENCES pya_identity.entity (id),
    to_id       text NOT NULL REFERENCES pya_identity.entity (id),
    decided_in  text NOT NULL,
    CHECK (from_id <> to_id)
);
