-- Pick Your AI catalog storage: DRAFT for review (internal-discussion #41).
-- File 040: immutable publication records, v1 projections, publish and
-- import functions.
--
-- Publishing reads exact authoring rows, builds a frozen-v1 document, inserts
-- it into the unchanged ai_builder table and records the exact members and a
-- SHA-256 digest of the stored body text. A published id is never reused for
-- different content; publishing identical content again is a no-op.

-- 1. Publication records --------------------------------------------------

CREATE TABLE catalog_store.snapshot_publications (
    snapshot_id text PRIMARY KEY REFERENCES ai_builder.catalog_snapshots (id),
    revision bigint NOT NULL CHECK (revision > 0),
    captured_at timestamptz NOT NULL,
    contract_version text NOT NULL REFERENCES catalog_store.contract_versions (id),
    item_count integer NOT NULL CHECK (item_count >= 1),
    body_jsonb_sha256 text NOT NULL CHECK (body_jsonb_sha256 ~ '^[0-9a-f]{64}$'),
    published_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE catalog_store.snapshot_members (
    snapshot_id text NOT NULL REFERENCES catalog_store.snapshot_publications (snapshot_id),
    ordinal integer NOT NULL CHECK (ordinal >= 1),
    item_id text NOT NULL,
    version text NOT NULL,
    PRIMARY KEY (snapshot_id, ordinal),
    UNIQUE (snapshot_id, item_id),
    FOREIGN KEY (item_id, version) REFERENCES catalog_store.item_versions (item_id, version)
);

CREATE INDEX snapshot_members_item_idx ON catalog_store.snapshot_members (item_id, version);

CREATE TABLE catalog_store.pricebook_publications (
    pricebook_id text PRIMARY KEY REFERENCES ai_builder.pricebooks (id),
    revision bigint NOT NULL CHECK (revision > 0),
    captured_at timestamptz NOT NULL,
    catalog_snapshot_id text REFERENCES catalog_store.snapshot_publications (snapshot_id),
    contract_version text NOT NULL REFERENCES catalog_store.contract_versions (id),
    rate_count integer NOT NULL CHECK (rate_count >= 1),
    body_jsonb_sha256 text NOT NULL CHECK (body_jsonb_sha256 ~ '^[0-9a-f]{64}$'),
    published_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE catalog_store.pricebook_members (
    pricebook_id text NOT NULL REFERENCES catalog_store.pricebook_publications (pricebook_id),
    ordinal integer NOT NULL CHECK (ordinal >= 1),
    rate_id text NOT NULL,
    rate_revision integer NOT NULL,
    PRIMARY KEY (pricebook_id, ordinal),
    UNIQUE (pricebook_id, rate_id),
    FOREIGN KEY (rate_id, rate_revision) REFERENCES catalog_store.price_rates (id, rate_revision)
);

CREATE INDEX pricebook_members_rate_idx ON catalog_store.pricebook_members (rate_id, rate_revision);

CREATE TABLE catalog_store.ruleset_publications (
    ruleset_id text NOT NULL,
    version text NOT NULL CHECK (version ~ '^[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?$'),
    document_published_at timestamptz NOT NULL,
    contract_version text NOT NULL REFERENCES catalog_store.contract_versions (id),
    rule_count integer NOT NULL CHECK (rule_count >= 1),
    body_jsonb_sha256 text NOT NULL CHECK (body_jsonb_sha256 ~ '^[0-9a-f]{64}$'),
    published_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (ruleset_id, version),
    FOREIGN KEY (ruleset_id, version) REFERENCES ai_builder.rulesets (id, version)
);

CREATE TABLE catalog_store.ruleset_members (
    ruleset_id text NOT NULL,
    version text NOT NULL,
    ordinal integer NOT NULL CHECK (ordinal >= 1),
    rule_id text NOT NULL,
    rule_revision integer NOT NULL,
    PRIMARY KEY (ruleset_id, version, ordinal),
    UNIQUE (ruleset_id, version, rule_id),
    FOREIGN KEY (ruleset_id, version)
        REFERENCES catalog_store.ruleset_publications (ruleset_id, version),
    FOREIGN KEY (rule_id, rule_revision) REFERENCES catalog_store.rules (id, rule_revision)
);

CREATE INDEX ruleset_members_rule_idx ON catalog_store.ruleset_members (rule_id, rule_revision);

CREATE TABLE catalog_store.graph_publications (
    graph_id text PRIMARY KEY REFERENCES ai_builder.dependency_graphs (id),
    revision bigint NOT NULL CHECK (revision > 0),
    contract_version text NOT NULL REFERENCES catalog_store.contract_versions (id),
    edge_count integer NOT NULL CHECK (edge_count >= 1),
    body_jsonb_sha256 text NOT NULL CHECK (body_jsonb_sha256 ~ '^[0-9a-f]{64}$'),
    published_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE catalog_store.graph_members (
    graph_id text NOT NULL REFERENCES catalog_store.graph_publications (graph_id),
    ordinal integer NOT NULL CHECK (ordinal >= 1),
    edge_id text NOT NULL,
    edge_revision integer NOT NULL,
    PRIMARY KEY (graph_id, ordinal),
    UNIQUE (graph_id, edge_id),
    FOREIGN KEY (edge_id, edge_revision)
        REFERENCES catalog_store.dependency_edges (id, edge_revision)
);

CREATE INDEX graph_members_edge_idx ON catalog_store.graph_members (edge_id, edge_revision);

-- Exact wire bytes. ai_builder stores jsonb, which normalizes whitespace, key
-- order and duplicate keys, so a digest over jsonb text is a database-internal
-- consistency check (body_jsonb_sha256), not the digest of bytes anybody
-- received. This table keeps the bytes that are served and their digest:
--   generated  bytes produced once, at publication, from the stored body
--              (UTF-8 of jsonb::text); served and verified as stored and
--              never regenerated, so a later PostgreSQL output change cannot
--              alter a published artifact.
--   received   bytes of a pre-existing artifact supplied at adoption, kept
--              verbatim with their own digest (whitespace and order intact).
-- Both must decode to JSON equal to the stored ai_builder body. One artifact
-- per origin per document; neither ever changes.
CREATE TABLE catalog_store.wire_artifacts (
    document_kind text NOT NULL
        CHECK (document_kind IN ('catalog_snapshot', 'pricebook', 'ruleset', 'dependency_graph')),
    document_id text NOT NULL,
    document_version text NOT NULL,
    origin text NOT NULL CHECK (origin IN ('generated', 'received')),
    media_type text NOT NULL DEFAULT 'application/json',
    wire_bytes bytea NOT NULL,
    wire_sha256 text GENERATED ALWAYS AS (encode(sha256(wire_bytes), 'hex')) STORED,
    recorded_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (document_kind, document_id, document_version, origin)
);

DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY[
        'snapshot_publications', 'snapshot_members',
        'pricebook_publications', 'pricebook_members',
        'ruleset_publications', 'ruleset_members',
        'graph_publications', 'graph_members', 'wire_artifacts'
    ] LOOP
        EXECUTE format(
            'CREATE TRIGGER %I BEFORE UPDATE OR DELETE ON catalog_store.%I '
            'FOR EACH ROW EXECUTE FUNCTION catalog_store.forbid_mutation()',
            t || '_immutable', t);
        EXECUTE format(
            'CREATE TRIGGER %I BEFORE TRUNCATE ON catalog_store.%I '
            'FOR EACH STATEMENT EXECUTE FUNCTION catalog_store.forbid_mutation()',
            t || '_no_truncate', t);
    END LOOP;
END
$$;

CREATE VIEW catalog_store.item_version_publications AS
SELECT m.item_id,
       m.version,
       i.kind,
       m.snapshot_id,
       p.revision AS snapshot_revision,
       p.captured_at,
       p.published_at
FROM catalog_store.snapshot_members m
JOIN catalog_store.snapshot_publications p USING (snapshot_id)
JOIN catalog_store.items i ON i.id = m.item_id;

-- 2. v1 projections -------------------------------------------------------
-- Each returns the v1 member object for one stored row, or NULL if the row
-- does not exist. Absent optional fields are omitted, not null.

CREATE FUNCTION catalog_store.project_v1_item(p_item_id text, p_version text)
RETURNS jsonb
LANGUAGE sql STABLE
AS $$
    SELECT catalog_store.jsonb_drop_null_keys(jsonb_build_object(
        'schema_version', v.schema_version,
        'id', v.item_id,
        'kind', i.kind,
        'tier', v.tier,
        'name', v.name,
        'version', v.version,
        'status', v.status,
        'billing_class', v.billing_class,
        'spec', v.spec,
        'description', v.description,
        'tags', to_jsonb(v.tags),
        'provenance', (
            SELECT jsonb_agg(catalog_store.jsonb_drop_null_keys(jsonb_build_object(
                       'source_uri', e.source_uri,
                       'checked_at', catalog_store.v1_timestamp(e.checked_at),
                       'verification_status', e.verification_status,
                       'notes', e.notes)) ORDER BY e.ordinal)
            FROM catalog_store.evidence e
            WHERE e.item_id = v.item_id AND e.version = v.version),
        'license', v.license,
        'updated_at', catalog_store.v1_timestamp(v.updated_at),
        'extensions', v.extensions))
    FROM catalog_store.item_versions v
    JOIN catalog_store.items i ON i.id = v.item_id
    WHERE v.item_id = p_item_id AND v.version = p_version
$$;

CREATE FUNCTION catalog_store.project_v1_rate(p_id text, p_revision integer)
RETURNS jsonb
LANGUAGE sql STABLE
AS $$
    SELECT catalog_store.jsonb_drop_null_keys(jsonb_build_object(
        'id', r.id,
        'catalog_item_id', r.catalog_item_id,
        'catalog_item_version', r.catalog_item_version,
        'meter', r.meter,
        'region', r.region,
        'unit_price', jsonb_build_object('amount', r.amount, 'currency', r.currency),
        'valid_from', catalog_store.v1_timestamp(r.valid_from),
        'valid_until', catalog_store.v1_timestamp(r.valid_until),
        'provenance', catalog_store.jsonb_drop_null_keys(jsonb_build_object(
            'source_uri', r.provenance_source_uri,
            'checked_at', catalog_store.v1_timestamp(r.provenance_checked_at),
            'verification_status', r.provenance_verification_status,
            'notes', r.provenance_notes)),
        'conditions', to_jsonb(r.conditions),
        'price_type', r.price_type))
    FROM catalog_store.price_rates r
    WHERE r.id = p_id AND r.rate_revision = p_revision
$$;

CREATE FUNCTION catalog_store.project_v1_rule(p_id text, p_revision integer)
RETURNS jsonb
LANGUAGE sql STABLE
AS $$
    SELECT catalog_store.jsonb_drop_null_keys(jsonb_build_object(
        'id', r.id,
        'severity', r.severity,
        'applies_when', r.applies_when,
        'assert', r.assert_expression,
        'on_unknown', r.on_unknown,
        'message', r.message,
        'remediation', r.remediation,
        'affected_kinds', (
            SELECT jsonb_agg(k.kind ORDER BY k.ordinal)
            FROM catalog_store.rule_affected_kinds k
            WHERE k.rule_id = r.id AND k.rule_revision = r.rule_revision),
        'owner', r.owner))
    FROM catalog_store.rules r
    WHERE r.id = p_id AND r.rule_revision = p_revision
$$;

CREATE FUNCTION catalog_store.project_v1_edge(p_id text, p_revision integer)
RETURNS jsonb
LANGUAGE sql STABLE
AS $$
    SELECT jsonb_build_object(
        'id', e.id,
        'dependent_kind', e.dependent_kind,
        'depends_on_kind', e.depends_on_kind,
        'relationship', e.relationship,
        'activation', e.activation,
        'rationale', e.rationale)
    FROM catalog_store.dependency_edges e
    WHERE e.id = p_id AND e.edge_revision = p_revision
$$;

-- Normalize timestamps in an incoming v1 member the same way the projection
-- renders them, so "same content" comparisons ignore offset spelling only.
CREATE FUNCTION catalog_store.v1_normalize_timestamps(doc jsonb, keys text[])
RETURNS jsonb
LANGUAGE sql STABLE
AS $$
    SELECT doc || coalesce((
        SELECT jsonb_object_agg(k, catalog_store.v1_timestamp((doc ->> k)::timestamptz))
        FROM unnest(keys) AS k
        WHERE jsonb_typeof(doc -> k) = 'string'), '{}'::jsonb)
$$;

CREATE FUNCTION catalog_store.v1_normalize_item(item jsonb)
RETURNS jsonb
LANGUAGE sql STABLE
AS $$
    SELECT catalog_store.v1_normalize_timestamps(item, ARRAY['updated_at'])
        || CASE WHEN jsonb_typeof(item -> 'provenance') = 'array' THEN
               jsonb_build_object('provenance', coalesce((
                   SELECT jsonb_agg(catalog_store.v1_normalize_timestamps(p, ARRAY['checked_at'])
                                    ORDER BY o)
                   FROM jsonb_array_elements(item -> 'provenance') WITH ORDINALITY AS t (p, o)),
                   '[]'::jsonb))
           ELSE '{}'::jsonb END
$$;

CREATE FUNCTION catalog_store.v1_normalize_rate(rate jsonb)
RETURNS jsonb
LANGUAGE sql STABLE
AS $$
    SELECT catalog_store.v1_normalize_timestamps(rate, ARRAY['valid_from', 'valid_until'])
        || CASE WHEN jsonb_typeof(rate -> 'provenance') = 'object' THEN
               jsonb_build_object('provenance',
                   catalog_store.v1_normalize_timestamps(rate -> 'provenance', ARRAY['checked_at']))
           ELSE '{}'::jsonb END
$$;

-- Stored body of a published v1 document, or NULL.
CREATE FUNCTION catalog_store.v1_document_body(p_kind text, p_id text, p_version text)
RETURNS jsonb
LANGUAGE sql STABLE
AS $$
    SELECT CASE p_kind
        WHEN 'catalog_snapshot' THEN (SELECT body FROM ai_builder.catalog_snapshots
                                      WHERE id = p_id AND revision::text = p_version)
        WHEN 'pricebook' THEN (SELECT body FROM ai_builder.pricebooks
                               WHERE id = p_id AND revision::text = p_version)
        WHEN 'ruleset' THEN (SELECT body FROM ai_builder.rulesets
                             WHERE id = p_id AND version = p_version)
        WHEN 'dependency_graph' THEN (SELECT body FROM ai_builder.dependency_graphs
                                      WHERE id = p_id AND revision::text = p_version)
    END
$$;

-- Record wire bytes for a published document after checking that they are
-- valid UTF-8 JSON equal to the stored body. Returns their SHA-256. Recording
-- the same bytes again is a no-op; different bytes for the same origin are
-- refused.
CREATE FUNCTION catalog_store.record_wire_artifact(
    p_kind text, p_id text, p_version text, p_origin text, p_bytes bytea)
RETURNS text
LANGUAGE plpgsql
AS $$
DECLARE
    v_body jsonb := catalog_store.v1_document_body(p_kind, p_id, p_version);
    v_existing bytea;
    v_parsed jsonb;
BEGIN
    IF v_body IS NULL THEN
        RAISE EXCEPTION 'catalog_store: no stored % %@%', p_kind, p_id, p_version
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    SELECT wire_bytes INTO v_existing FROM catalog_store.wire_artifacts
    WHERE document_kind = p_kind AND document_id = p_id
      AND document_version = p_version AND origin = p_origin;
    IF FOUND THEN
        IF v_existing = p_bytes THEN
            RETURN encode(sha256(p_bytes), 'hex');
        END IF;
        RAISE EXCEPTION 'catalog_store: % bytes for % %@% are already recorded and differ',
            p_origin, p_kind, p_id, p_version
            USING ERRCODE = 'unique_violation';
    END IF;
    BEGIN
        v_parsed := convert_from(p_bytes, 'UTF8')::jsonb;
    EXCEPTION WHEN others THEN
        RAISE EXCEPTION 'catalog_store: % bytes for % % are not UTF-8 JSON (%)',
            p_origin, p_kind, p_id, SQLERRM
            USING ERRCODE = 'invalid_parameter_value';
    END;
    IF v_parsed IS DISTINCT FROM v_body THEN
        RAISE EXCEPTION 'catalog_store: % bytes for % % do not decode to the stored body',
            p_origin, p_kind, p_id
            USING ERRCODE = 'data_exception';
    END IF;
    INSERT INTO catalog_store.wire_artifacts
        (document_kind, document_id, document_version, origin, wire_bytes)
    VALUES (p_kind, p_id, p_version, p_origin, p_bytes);
    RETURN encode(sha256(p_bytes), 'hex');
END
$$;

-- Bytes to serve: received bytes when an artifact was adopted with them,
-- otherwise the bytes generated at publication. Never re-serialized.
CREATE FUNCTION catalog_store.wire_artifact(p_kind text, p_id text, p_version text)
RETURNS TABLE (origin text, wire_bytes bytea, wire_sha256 text)
LANGUAGE sql STABLE
AS $$
    SELECT w.origin, w.wire_bytes, w.wire_sha256
    FROM catalog_store.wire_artifacts w
    WHERE w.document_kind = p_kind AND w.document_id = p_id AND w.document_version = p_version
    ORDER BY w.origin = 'received' DESC
    LIMIT 1
$$;

-- Readback for every stored artifact of a document: digest recomputed from
-- the bytes and JSON equality with the stored body.
CREATE FUNCTION catalog_store.verify_wire_artifacts(p_kind text, p_id text, p_version text)
RETURNS boolean
LANGUAGE sql STABLE
AS $$
    SELECT count(*) > 0
       AND coalesce(bool_and(encode(sha256(w.wire_bytes), 'hex') = w.wire_sha256
                    AND convert_from(w.wire_bytes, 'UTF8')::jsonb
                        = catalog_store.v1_document_body(p_kind, p_id, p_version)), false)
    FROM catalog_store.wire_artifacts w
    WHERE w.document_kind = p_kind AND w.document_id = p_id AND w.document_version = p_version
$$;

CREATE FUNCTION catalog_store.publish_result(
    p_kind text, p_id text, p_version text, p_body_digest text, p_created boolean)
RETURNS jsonb
LANGUAGE sql STABLE
AS $$
    SELECT catalog_store.jsonb_drop_null_keys(jsonb_build_object(
        'kind', p_kind, 'id', p_id, 'version', p_version,
        'body_jsonb_sha256', p_body_digest,
        'wire_sha256', (SELECT wire_sha256 FROM catalog_store.wire_artifacts
                        WHERE document_kind = p_kind AND document_id = p_id
                          AND document_version = p_version AND origin = 'generated'),
        'received_wire_sha256', (SELECT wire_sha256 FROM catalog_store.wire_artifacts
                                 WHERE document_kind = p_kind AND document_id = p_id
                                   AND document_version = p_version AND origin = 'received'),
        'created', p_created))
$$;

-- 3. Publish ---------------------------------------------------------------

CREATE FUNCTION catalog_store.begin_publish()
RETURNS void
LANGUAGE plpgsql
AS $$
BEGIN
    -- Statements inside the publish function must see edits committed while
    -- it waited for the lock; that holds under READ COMMITTED only.
    IF current_setting('transaction_isolation') <> 'read committed' THEN
        RAISE EXCEPTION 'catalog_store: publish requires READ COMMITTED isolation, not %',
            current_setting('transaction_isolation')
            USING ERRCODE = 'invalid_transaction_state';
    END IF;
    PERFORM pg_advisory_xact_lock(41, 1);
END
$$;

-- Members: a non-empty JSON array of objects with a string "id" and a
-- "<rev_key>" (string version for items, positive integer for revisions),
-- each id at most once.
CREATE FUNCTION catalog_store.assert_member_refs(p_members jsonb, p_rev_key text)
RETURNS void
LANGUAGE plpgsql
AS $$
DECLARE
    dup text;
BEGIN
    IF jsonb_typeof(p_members) IS DISTINCT FROM 'array' OR jsonb_array_length(p_members) = 0 THEN
        RAISE EXCEPTION 'catalog_store: members must be a non-empty JSON array'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    IF EXISTS (
        SELECT 1 FROM jsonb_array_elements(p_members) AS m
        WHERE jsonb_typeof(m) <> 'object'
           OR jsonb_typeof(m -> 'id') IS DISTINCT FROM 'string'
           OR (p_rev_key = 'version' AND jsonb_typeof(m -> p_rev_key) IS DISTINCT FROM 'string')
           OR (p_rev_key = 'revision' AND (jsonb_typeof(m -> p_rev_key) IS DISTINCT FROM 'number'
                                           OR (m ->> p_rev_key) !~ '^[1-9][0-9]{0,8}$'))
    ) THEN
        RAISE EXCEPTION 'catalog_store: each member needs a string id and a valid %', p_rev_key
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    SELECT m ->> 'id' INTO dup
    FROM jsonb_array_elements(p_members) AS m
    GROUP BY m ->> 'id'
    HAVING count(*) > 1
    LIMIT 1;
    IF dup IS NOT NULL THEN
        RAISE EXCEPTION 'catalog_store: member % appears more than once', dup
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
END
$$;

CREATE FUNCTION catalog_store.publish_v1_catalog_snapshot(
    p_snapshot_id text,
    p_revision bigint,
    p_captured_at timestamptz,
    p_members jsonb)
RETURNS jsonb
LANGUAGE plpgsql
AS $$
DECLARE
    m record;
    v_body jsonb;
    v_digest text;
    v_existing jsonb;
BEGIN
    PERFORM catalog_store.begin_publish();
    PERFORM catalog_store.assert_member_refs(p_members, 'version');

    FOR m IN
        SELECT r ->> 'id' AS id, r ->> 'version' AS version,
               v.item_id IS NOT NULL AS has_version, k.introduced_in,
               EXISTS (SELECT 1 FROM catalog_store.evidence e
                       WHERE e.item_id = v.item_id AND e.version = v.version) AS has_evidence
        FROM jsonb_array_elements(p_members) AS r
        LEFT JOIN catalog_store.item_versions v
               ON v.item_id = r ->> 'id' AND v.version = r ->> 'version'
        LEFT JOIN catalog_store.items i ON i.id = v.item_id
        LEFT JOIN catalog_store.kind_registry k ON k.kind = i.kind
    LOOP
        IF NOT m.has_version THEN
            RAISE EXCEPTION 'catalog_store: unknown item version %@%', m.id, m.version
                USING ERRCODE = 'foreign_key_violation';
        ELSIF m.introduced_in IS DISTINCT FROM 'ai-builder-contract-v1@1.0.0' THEN
            RAISE EXCEPTION 'catalog_store: %@% has a kind outside v1 (%); withheld from v1 snapshots',
                m.id, m.version, m.introduced_in
                USING ERRCODE = 'check_violation';
        ELSIF NOT m.has_evidence THEN
            RAISE EXCEPTION 'catalog_store: %@% has no provenance; v1 requires at least one entry',
                m.id, m.version
                USING ERRCODE = 'check_violation';
        END IF;
    END LOOP;

    v_body := jsonb_build_object(
        'schema_version', '1.0.0',
        'id', p_snapshot_id,
        'revision', p_revision,
        'captured_at', catalog_store.v1_timestamp(p_captured_at),
        'items', (
            SELECT jsonb_agg(catalog_store.project_v1_item(r ->> 'id', r ->> 'version') ORDER BY o)
            FROM jsonb_array_elements(p_members) WITH ORDINALITY AS t (r, o)));
    v_digest := encode(sha256(convert_to(v_body::text, 'UTF8')), 'hex');

    SELECT s.body INTO v_existing FROM ai_builder.catalog_snapshots s WHERE s.id = p_snapshot_id;
    IF FOUND THEN
        IF v_existing = v_body AND EXISTS (
            SELECT 1 FROM catalog_store.snapshot_publications WHERE snapshot_id = p_snapshot_id) THEN
            RETURN catalog_store.publish_result('catalog_snapshot', p_snapshot_id, p_revision::text, v_digest, false);
        END IF;
        RAISE EXCEPTION 'catalog_store: catalog snapshot % already exists with different content',
            p_snapshot_id
            USING ERRCODE = 'unique_violation',
                  HINT = 'Snapshot ids are immutable; publish under a new id.';
    END IF;

    INSERT INTO ai_builder.catalog_snapshots (id, revision, captured_at, body)
    VALUES (p_snapshot_id, p_revision, p_captured_at, v_body);
    INSERT INTO catalog_store.snapshot_publications
        (snapshot_id, revision, captured_at, contract_version, item_count, body_jsonb_sha256)
    VALUES (p_snapshot_id, p_revision, p_captured_at, 'ai-builder-contract-v1@1.0.0',
            jsonb_array_length(p_members), v_digest);
    INSERT INTO catalog_store.snapshot_members (snapshot_id, ordinal, item_id, version)
    SELECT p_snapshot_id, o, r ->> 'id', r ->> 'version'
    FROM jsonb_array_elements(p_members) WITH ORDINALITY AS t (r, o);

    PERFORM catalog_store.record_wire_artifact('catalog_snapshot', p_snapshot_id, p_revision::text,
        'generated', convert_to(v_body::text, 'UTF8'));
    RETURN catalog_store.publish_result('catalog_snapshot', p_snapshot_id, p_revision::text, v_digest, true);
END
$$;

CREATE FUNCTION catalog_store.publish_v1_pricebook(
    p_pricebook_id text,
    p_revision bigint,
    p_captured_at timestamptz,
    p_members jsonb,
    p_catalog_snapshot_id text DEFAULT NULL)
RETURNS jsonb
LANGUAGE plpgsql
AS $$
DECLARE
    missing text;
    v_body jsonb;
    v_digest text;
    v_existing jsonb;
BEGIN
    PERFORM catalog_store.begin_publish();
    PERFORM catalog_store.assert_member_refs(p_members, 'revision');

    SELECT (r ->> 'id') || '#' || (r ->> 'revision') INTO missing
    FROM jsonb_array_elements(p_members) AS r
    WHERE NOT EXISTS (SELECT 1 FROM catalog_store.price_rates p
                      WHERE p.id = r ->> 'id' AND p.rate_revision = (r ->> 'revision')::integer)
    LIMIT 1;
    IF missing IS NOT NULL THEN
        RAISE EXCEPTION 'catalog_store: unknown price rate %', missing
            USING ERRCODE = 'foreign_key_violation';
    END IF;

    IF p_catalog_snapshot_id IS NOT NULL THEN
        IF NOT EXISTS (SELECT 1 FROM catalog_store.snapshot_publications
                       WHERE snapshot_id = p_catalog_snapshot_id) THEN
            RAISE EXCEPTION 'catalog_store: catalog snapshot % is not published', p_catalog_snapshot_id
                USING ERRCODE = 'foreign_key_violation';
        END IF;
        SELECT p.id || ' -> ' || p.catalog_item_id || '@' || p.catalog_item_version INTO missing
        FROM jsonb_array_elements(p_members) AS r
        JOIN catalog_store.price_rates p
          ON p.id = r ->> 'id' AND p.rate_revision = (r ->> 'revision')::integer
        WHERE NOT EXISTS (
            SELECT 1 FROM catalog_store.snapshot_members s
            WHERE s.snapshot_id = p_catalog_snapshot_id
              AND s.item_id = p.catalog_item_id AND s.version = p.catalog_item_version)
        LIMIT 1;
        IF missing IS NOT NULL THEN
            RAISE EXCEPTION 'catalog_store: rate % is not in catalog snapshot %',
                missing, p_catalog_snapshot_id
                USING ERRCODE = 'foreign_key_violation';
        END IF;
    END IF;

    v_body := jsonb_build_object(
        'schema_version', '1.0.0',
        'id', p_pricebook_id,
        'revision', p_revision,
        'captured_at', catalog_store.v1_timestamp(p_captured_at),
        'rates', (
            SELECT jsonb_agg(catalog_store.project_v1_rate(r ->> 'id', (r ->> 'revision')::integer)
                             ORDER BY o)
            FROM jsonb_array_elements(p_members) WITH ORDINALITY AS t (r, o)));
    v_digest := encode(sha256(convert_to(v_body::text, 'UTF8')), 'hex');

    SELECT b.body INTO v_existing FROM ai_builder.pricebooks b WHERE b.id = p_pricebook_id;
    IF FOUND THEN
        IF v_existing = v_body AND EXISTS (
            SELECT 1 FROM catalog_store.pricebook_publications
            WHERE pricebook_id = p_pricebook_id
              AND catalog_snapshot_id IS NOT DISTINCT FROM p_catalog_snapshot_id) THEN
            RETURN catalog_store.publish_result('pricebook', p_pricebook_id, p_revision::text, v_digest, false);
        END IF;
        RAISE EXCEPTION 'catalog_store: pricebook % already exists with different content',
            p_pricebook_id
            USING ERRCODE = 'unique_violation';
    END IF;

    INSERT INTO ai_builder.pricebooks (id, revision, body)
    VALUES (p_pricebook_id, p_revision, v_body);
    INSERT INTO catalog_store.pricebook_publications
        (pricebook_id, revision, captured_at, catalog_snapshot_id, contract_version,
         rate_count, body_jsonb_sha256)
    VALUES (p_pricebook_id, p_revision, p_captured_at, p_catalog_snapshot_id,
            'ai-builder-contract-v1@1.0.0', jsonb_array_length(p_members), v_digest);
    INSERT INTO catalog_store.pricebook_members (pricebook_id, ordinal, rate_id, rate_revision)
    SELECT p_pricebook_id, o, r ->> 'id', (r ->> 'revision')::integer
    FROM jsonb_array_elements(p_members) WITH ORDINALITY AS t (r, o);

    PERFORM catalog_store.record_wire_artifact('pricebook', p_pricebook_id, p_revision::text,
        'generated', convert_to(v_body::text, 'UTF8'));
    RETURN catalog_store.publish_result('pricebook', p_pricebook_id, p_revision::text, v_digest, true);
END
$$;

CREATE FUNCTION catalog_store.publish_v1_ruleset(
    p_ruleset_id text,
    p_version text,
    p_published_at timestamptz,
    p_members jsonb)
RETURNS jsonb
LANGUAGE plpgsql
AS $$
DECLARE
    bad text;
    v_body jsonb;
    v_digest text;
    v_existing jsonb;
BEGIN
    PERFORM catalog_store.begin_publish();
    PERFORM catalog_store.assert_member_refs(p_members, 'revision');

    SELECT (r ->> 'id') || '#' || (r ->> 'revision') INTO bad
    FROM jsonb_array_elements(p_members) AS r
    WHERE NOT EXISTS (SELECT 1 FROM catalog_store.rules x
                      WHERE x.id = r ->> 'id' AND x.rule_revision = (r ->> 'revision')::integer)
    LIMIT 1;
    IF bad IS NOT NULL THEN
        RAISE EXCEPTION 'catalog_store: unknown rule %', bad USING ERRCODE = 'foreign_key_violation';
    END IF;

    SELECT (r ->> 'id') || '#' || (r ->> 'revision') INTO bad
    FROM jsonb_array_elements(p_members) AS r
    WHERE NOT EXISTS (SELECT 1 FROM catalog_store.rule_affected_kinds a
                      WHERE a.rule_id = r ->> 'id' AND a.rule_revision = (r ->> 'revision')::integer)
       OR EXISTS (SELECT 1 FROM catalog_store.rule_affected_kinds a
                  JOIN catalog_store.kind_registry k ON k.kind = a.kind
                  WHERE a.rule_id = r ->> 'id' AND a.rule_revision = (r ->> 'revision')::integer
                    AND k.introduced_in <> 'ai-builder-contract-v1@1.0.0')
    LIMIT 1;
    IF bad IS NOT NULL THEN
        RAISE EXCEPTION 'catalog_store: rule % needs at least one affected kind, all within v1', bad
            USING ERRCODE = 'check_violation';
    END IF;

    v_body := jsonb_build_object(
        'schema_version', '1.0.0',
        'id', p_ruleset_id,
        'version', p_version,
        'published_at', catalog_store.v1_timestamp(p_published_at),
        'rules', (
            SELECT jsonb_agg(catalog_store.project_v1_rule(r ->> 'id', (r ->> 'revision')::integer)
                             ORDER BY o)
            FROM jsonb_array_elements(p_members) WITH ORDINALITY AS t (r, o)));
    v_digest := encode(sha256(convert_to(v_body::text, 'UTF8')), 'hex');

    SELECT s.body INTO v_existing FROM ai_builder.rulesets s
    WHERE s.id = p_ruleset_id AND s.version = p_version;
    IF FOUND THEN
        IF v_existing = v_body AND EXISTS (
            SELECT 1 FROM catalog_store.ruleset_publications
            WHERE ruleset_id = p_ruleset_id AND version = p_version) THEN
            RETURN catalog_store.publish_result('ruleset', p_ruleset_id, p_version, v_digest, false);
        END IF;
        RAISE EXCEPTION 'catalog_store: ruleset %@% already exists with different content',
            p_ruleset_id, p_version
            USING ERRCODE = 'unique_violation';
    END IF;

    INSERT INTO ai_builder.rulesets (id, version, body)
    VALUES (p_ruleset_id, p_version, v_body);
    INSERT INTO catalog_store.ruleset_publications
        (ruleset_id, version, document_published_at, contract_version, rule_count, body_jsonb_sha256)
    VALUES (p_ruleset_id, p_version, p_published_at, 'ai-builder-contract-v1@1.0.0',
            jsonb_array_length(p_members), v_digest);
    INSERT INTO catalog_store.ruleset_members (ruleset_id, version, ordinal, rule_id, rule_revision)
    SELECT p_ruleset_id, p_version, o, r ->> 'id', (r ->> 'revision')::integer
    FROM jsonb_array_elements(p_members) WITH ORDINALITY AS t (r, o);

    PERFORM catalog_store.record_wire_artifact('ruleset', p_ruleset_id, p_version,
        'generated', convert_to(v_body::text, 'UTF8'));
    RETURN catalog_store.publish_result('ruleset', p_ruleset_id, p_version, v_digest, true);
END
$$;

CREATE FUNCTION catalog_store.publish_v1_dependency_graph(
    p_graph_id text,
    p_revision bigint,
    p_members jsonb)
RETURNS jsonb
LANGUAGE plpgsql
AS $$
DECLARE
    bad text;
    v_body jsonb;
    v_digest text;
    v_existing jsonb;
BEGIN
    PERFORM catalog_store.begin_publish();
    PERFORM catalog_store.assert_member_refs(p_members, 'revision');

    SELECT (r ->> 'id') || '#' || (r ->> 'revision') INTO bad
    FROM jsonb_array_elements(p_members) AS r
    LEFT JOIN catalog_store.dependency_edges e
           ON e.id = r ->> 'id' AND e.edge_revision = (r ->> 'revision')::integer
    LEFT JOIN catalog_store.kind_registry a ON a.kind = e.dependent_kind
    LEFT JOIN catalog_store.kind_registry b ON b.kind = e.depends_on_kind
    WHERE e.id IS NULL
       OR a.introduced_in <> 'ai-builder-contract-v1@1.0.0'
       OR b.introduced_in <> 'ai-builder-contract-v1@1.0.0'
    LIMIT 1;
    IF bad IS NOT NULL THEN
        RAISE EXCEPTION 'catalog_store: edge % is unknown or uses a kind outside v1', bad
            USING ERRCODE = 'foreign_key_violation';
    END IF;

    v_body := jsonb_build_object(
        'schema_version', '1.0.0',
        'id', p_graph_id,
        'revision', p_revision,
        'edges', (
            SELECT jsonb_agg(catalog_store.project_v1_edge(r ->> 'id', (r ->> 'revision')::integer)
                             ORDER BY o)
            FROM jsonb_array_elements(p_members) WITH ORDINALITY AS t (r, o)));
    v_digest := encode(sha256(convert_to(v_body::text, 'UTF8')), 'hex');

    SELECT g.body INTO v_existing FROM ai_builder.dependency_graphs g WHERE g.id = p_graph_id;
    IF FOUND THEN
        IF v_existing = v_body AND EXISTS (
            SELECT 1 FROM catalog_store.graph_publications WHERE graph_id = p_graph_id) THEN
            RETURN catalog_store.publish_result('dependency_graph', p_graph_id, p_revision::text, v_digest, false);
        END IF;
        RAISE EXCEPTION 'catalog_store: dependency graph % already exists with different content',
            p_graph_id
            USING ERRCODE = 'unique_violation';
    END IF;

    INSERT INTO ai_builder.dependency_graphs (id, revision, body)
    VALUES (p_graph_id, p_revision, v_body);
    INSERT INTO catalog_store.graph_publications
        (graph_id, revision, contract_version, edge_count, body_jsonb_sha256)
    VALUES (p_graph_id, p_revision, 'ai-builder-contract-v1@1.0.0',
            jsonb_array_length(p_members), v_digest);
    INSERT INTO catalog_store.graph_members (graph_id, ordinal, edge_id, edge_revision)
    SELECT p_graph_id, o, r ->> 'id', (r ->> 'revision')::integer
    FROM jsonb_array_elements(p_members) WITH ORDINALITY AS t (r, o);

    PERFORM catalog_store.record_wire_artifact('dependency_graph', p_graph_id, p_revision::text,
        'generated', convert_to(v_body::text, 'UTF8'));
    RETURN catalog_store.publish_result('dependency_graph', p_graph_id, p_revision::text, v_digest, true);
END
$$;

-- Readback: rebuild a published snapshot from its recorded members and
-- compare it with the stored v1 body and digest.
CREATE FUNCTION catalog_store.verify_v1_catalog_snapshot(p_snapshot_id text)
RETURNS boolean
LANGUAGE sql STABLE
AS $$
    SELECT s.body = jsonb_build_object(
               'schema_version', '1.0.0',
               'id', p.snapshot_id,
               'revision', p.revision,
               'captured_at', catalog_store.v1_timestamp(p.captured_at),
               'items', (
                   SELECT jsonb_agg(catalog_store.project_v1_item(m.item_id, m.version)
                                    ORDER BY m.ordinal)
                   FROM catalog_store.snapshot_members m
                   WHERE m.snapshot_id = p.snapshot_id))
       AND encode(sha256(convert_to(s.body::text, 'UTF8')), 'hex') = p.body_jsonb_sha256
    FROM catalog_store.snapshot_publications p
    JOIN ai_builder.catalog_snapshots s ON s.id = p.snapshot_id
    WHERE p.snapshot_id = p_snapshot_id
$$;

-- 4. Import of existing v1 documents --------------------------------------
-- Imports load authoring rows from a v1 document so existing JSONB snapshots
-- can be migrated. Each imported member is re-projected and compared with
-- the input; any field the tables cannot represent aborts the import instead
-- of being dropped. Imports do not publish. JSON Schema validation of the
-- input remains the application's job (see the v1 SQL header).

CREATE FUNCTION catalog_store.import_v1_item(p_item jsonb)
RETURNS jsonb
LANGUAGE plpgsql
AS $$
DECLARE
    v_id text := p_item ->> 'id';
    v_version text := p_item ->> 'version';
    v_kind text := p_item ->> 'kind';
    v_existing_kind text;
    v_existing jsonb;
    v_expected jsonb := catalog_store.v1_normalize_item(p_item);
BEGIN
    IF v_id IS NULL OR v_version IS NULL OR v_kind IS NULL THEN
        RAISE EXCEPTION 'catalog_store: catalog item needs id, version and kind'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;

    INSERT INTO catalog_store.items (id, kind) VALUES (v_id, v_kind)
    ON CONFLICT (id) DO NOTHING;
    SELECT kind INTO v_existing_kind FROM catalog_store.items WHERE id = v_id;
    IF v_existing_kind <> v_kind THEN
        RAISE EXCEPTION 'catalog_store: item % already exists with kind %, not %',
            v_id, v_existing_kind, v_kind
            USING ERRCODE = 'unique_violation';
    END IF;

    v_existing := catalog_store.project_v1_item(v_id, v_version);
    IF v_existing IS NOT NULL THEN
        IF v_existing <> v_expected THEN
            RAISE EXCEPTION 'catalog_store: item version %@% already exists with different content',
                v_id, v_version
                USING ERRCODE = 'unique_violation',
                      HINT = 'Import the changed item under a new version string.';
        END IF;
        RETURN jsonb_build_object('id', v_id, 'version', v_version);
    END IF;

    INSERT INTO catalog_store.item_versions
        (item_id, version, schema_version, tier, name, status, billing_class, spec,
         description, tags, license, extensions, updated_at)
    VALUES (
        v_id, v_version, p_item ->> 'schema_version', p_item ->> 'tier', p_item ->> 'name',
        p_item ->> 'status', p_item ->> 'billing_class', p_item -> 'spec',
        p_item ->> 'description',
        CASE WHEN p_item ? 'tags' THEN ARRAY(
            SELECT t FROM jsonb_array_elements_text(p_item -> 'tags') WITH ORDINALITY AS x (t, o)
            ORDER BY o) END,
        p_item -> 'license', p_item -> 'extensions', (p_item ->> 'updated_at')::timestamptz);

    INSERT INTO catalog_store.evidence
        (item_id, version, ordinal, source_uri, checked_at, verification_status, notes)
    SELECT v_id, v_version, o, p ->> 'source_uri', (p ->> 'checked_at')::timestamptz,
           p ->> 'verification_status', p ->> 'notes'
    FROM jsonb_array_elements(p_item -> 'provenance') WITH ORDINALITY AS t (p, o);

    IF catalog_store.project_v1_item(v_id, v_version) IS DISTINCT FROM v_expected THEN
        RAISE EXCEPTION 'catalog_store: item %@% does not round-trip; unsupported or malformed fields',
            v_id, v_version
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    RETURN jsonb_build_object('id', v_id, 'version', v_version);
END
$$;

-- Returns the snapshot's members as [{"id","version"}, ...] in document order,
-- ready to pass to publish_v1_catalog_snapshot.
CREATE FUNCTION catalog_store.import_v1_catalog_snapshot(p_doc jsonb)
RETURNS jsonb
LANGUAGE plpgsql
AS $$
DECLARE
    v_item jsonb;
    v_refs jsonb := '[]'::jsonb;
BEGIN
    IF jsonb_typeof(p_doc) IS DISTINCT FROM 'object'
       OR p_doc ->> 'schema_version' IS DISTINCT FROM '1.0.0'
       OR jsonb_typeof(p_doc -> 'items') IS DISTINCT FROM 'array' THEN
        RAISE EXCEPTION 'catalog_store: not a v1 catalog snapshot document'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    FOR v_item IN
        SELECT i FROM jsonb_array_elements(p_doc -> 'items') WITH ORDINALITY AS t (i, o) ORDER BY o
    LOOP
        v_refs := v_refs || jsonb_build_array(catalog_store.import_v1_item(v_item));
    END LOOP;
    RETURN v_refs;
END
$$;

-- Rates, rules and edges have no version in v1. An incoming member identical
-- to an existing revision reuses it; otherwise it becomes revision max + 1.

CREATE FUNCTION catalog_store.import_v1_pricebook(p_doc jsonb)
RETURNS jsonb
LANGUAGE plpgsql
AS $$
DECLARE
    v_rate jsonb;
    v_expected jsonb;
    v_id text;
    v_rev integer;
    v_refs jsonb := '[]'::jsonb;
BEGIN
    IF jsonb_typeof(p_doc) IS DISTINCT FROM 'object'
       OR p_doc ->> 'schema_version' IS DISTINCT FROM '1.0.0'
       OR jsonb_typeof(p_doc -> 'rates') IS DISTINCT FROM 'array' THEN
        RAISE EXCEPTION 'catalog_store: not a v1 pricebook document'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    FOR v_rate IN
        SELECT r FROM jsonb_array_elements(p_doc -> 'rates') WITH ORDINALITY AS t (r, o) ORDER BY o
    LOOP
        v_id := v_rate ->> 'id';
        v_expected := catalog_store.v1_normalize_rate(v_rate);
        SELECT p.rate_revision INTO v_rev
        FROM catalog_store.price_rates p
        WHERE p.id = v_id AND catalog_store.project_v1_rate(p.id, p.rate_revision) = v_expected
        ORDER BY p.rate_revision
        LIMIT 1;
        IF v_rev IS NULL THEN
            SELECT coalesce(max(rate_revision), 0) + 1 INTO v_rev
            FROM catalog_store.price_rates WHERE id = v_id;
            INSERT INTO catalog_store.price_rates
                (id, rate_revision, catalog_item_id, catalog_item_version, meter, region,
                 amount, currency, valid_from, valid_until, provenance_source_uri,
                 provenance_checked_at, provenance_verification_status, provenance_notes,
                 conditions, price_type)
            VALUES (
                v_id, v_rev, v_rate ->> 'catalog_item_id', v_rate ->> 'catalog_item_version',
                v_rate ->> 'meter', v_rate ->> 'region',
                v_rate -> 'unit_price' ->> 'amount', v_rate -> 'unit_price' ->> 'currency',
                (v_rate ->> 'valid_from')::timestamptz, (v_rate ->> 'valid_until')::timestamptz,
                v_rate -> 'provenance' ->> 'source_uri',
                (v_rate -> 'provenance' ->> 'checked_at')::timestamptz,
                v_rate -> 'provenance' ->> 'verification_status',
                v_rate -> 'provenance' ->> 'notes',
                CASE WHEN v_rate ? 'conditions' THEN ARRAY(
                    SELECT c FROM jsonb_array_elements_text(v_rate -> 'conditions')
                                  WITH ORDINALITY AS x (c, o) ORDER BY o) END,
                v_rate ->> 'price_type');
            IF catalog_store.project_v1_rate(v_id, v_rev) IS DISTINCT FROM v_expected THEN
                RAISE EXCEPTION 'catalog_store: rate % does not round-trip; unsupported or malformed fields',
                    v_id
                    USING ERRCODE = 'invalid_parameter_value';
            END IF;
        END IF;
        v_refs := v_refs || jsonb_build_array(jsonb_build_object('id', v_id, 'revision', v_rev));
    END LOOP;
    RETURN v_refs;
END
$$;

CREATE FUNCTION catalog_store.import_v1_ruleset(p_doc jsonb)
RETURNS jsonb
LANGUAGE plpgsql
AS $$
DECLARE
    v_rule jsonb;
    v_id text;
    v_rev integer;
    v_refs jsonb := '[]'::jsonb;
BEGIN
    IF jsonb_typeof(p_doc) IS DISTINCT FROM 'object'
       OR p_doc ->> 'schema_version' IS DISTINCT FROM '1.0.0'
       OR jsonb_typeof(p_doc -> 'rules') IS DISTINCT FROM 'array' THEN
        RAISE EXCEPTION 'catalog_store: not a v1 ruleset document'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    FOR v_rule IN
        SELECT r FROM jsonb_array_elements(p_doc -> 'rules') WITH ORDINALITY AS t (r, o) ORDER BY o
    LOOP
        v_id := v_rule ->> 'id';
        SELECT x.rule_revision INTO v_rev
        FROM catalog_store.rules x
        WHERE x.id = v_id AND catalog_store.project_v1_rule(x.id, x.rule_revision) = v_rule
        ORDER BY x.rule_revision
        LIMIT 1;
        IF v_rev IS NULL THEN
            SELECT coalesce(max(rule_revision), 0) + 1 INTO v_rev
            FROM catalog_store.rules WHERE id = v_id;
            INSERT INTO catalog_store.rules
                (id, rule_revision, severity, applies_when, assert_expression, on_unknown,
                 message, remediation, owner)
            VALUES (v_id, v_rev, v_rule ->> 'severity', v_rule -> 'applies_when',
                    v_rule -> 'assert', v_rule ->> 'on_unknown', v_rule ->> 'message',
                    v_rule ->> 'remediation', v_rule ->> 'owner');
            INSERT INTO catalog_store.rule_affected_kinds (rule_id, rule_revision, ordinal, kind)
            SELECT v_id, v_rev, o, k
            FROM jsonb_array_elements_text(v_rule -> 'affected_kinds') WITH ORDINALITY AS t (k, o);
            IF catalog_store.project_v1_rule(v_id, v_rev) IS DISTINCT FROM v_rule THEN
                RAISE EXCEPTION 'catalog_store: rule % does not round-trip; unsupported or malformed fields',
                    v_id
                    USING ERRCODE = 'invalid_parameter_value';
            END IF;
        END IF;
        v_refs := v_refs || jsonb_build_array(jsonb_build_object('id', v_id, 'revision', v_rev));
    END LOOP;
    RETURN v_refs;
END
$$;

CREATE FUNCTION catalog_store.import_v1_dependency_graph(p_doc jsonb)
RETURNS jsonb
LANGUAGE plpgsql
AS $$
DECLARE
    v_edge jsonb;
    v_id text;
    v_rev integer;
    v_refs jsonb := '[]'::jsonb;
BEGIN
    IF jsonb_typeof(p_doc) IS DISTINCT FROM 'object'
       OR p_doc ->> 'schema_version' IS DISTINCT FROM '1.0.0'
       OR jsonb_typeof(p_doc -> 'edges') IS DISTINCT FROM 'array' THEN
        RAISE EXCEPTION 'catalog_store: not a v1 dependency graph document'
            USING ERRCODE = 'invalid_parameter_value';
    END IF;
    FOR v_edge IN
        SELECT e FROM jsonb_array_elements(p_doc -> 'edges') WITH ORDINALITY AS t (e, o) ORDER BY o
    LOOP
        v_id := v_edge ->> 'id';
        SELECT x.edge_revision INTO v_rev
        FROM catalog_store.dependency_edges x
        WHERE x.id = v_id AND catalog_store.project_v1_edge(x.id, x.edge_revision) = v_edge
        ORDER BY x.edge_revision
        LIMIT 1;
        IF v_rev IS NULL THEN
            SELECT coalesce(max(edge_revision), 0) + 1 INTO v_rev
            FROM catalog_store.dependency_edges WHERE id = v_id;
            INSERT INTO catalog_store.dependency_edges
                (id, edge_revision, dependent_kind, depends_on_kind, relationship, activation,
                 rationale)
            VALUES (v_id, v_rev, v_edge ->> 'dependent_kind', v_edge ->> 'depends_on_kind',
                    v_edge ->> 'relationship', v_edge ->> 'activation', v_edge ->> 'rationale');
            IF catalog_store.project_v1_edge(v_id, v_rev) IS DISTINCT FROM v_edge THEN
                RAISE EXCEPTION 'catalog_store: edge % does not round-trip; unsupported or malformed fields',
                    v_id
                    USING ERRCODE = 'invalid_parameter_value';
            END IF;
        END IF;
        v_refs := v_refs || jsonb_build_array(jsonb_build_object('id', v_id, 'revision', v_rev));
    END LOOP;
    RETURN v_refs;
END
$$;

-- 5. Adopting snapshots that already exist ----------------------------------
-- A catalog snapshot written to ai_builder.catalog_snapshots before this
-- draft (or by another writer) is adopted without rewriting it: its body is
-- imported into authoring rows, the members and body digest are recorded, and
-- the exact re-projection is verified. The ai_builder row is never updated.
-- p_received_bytes, when the original artifact bytes are available, are kept
-- verbatim as the 'received' wire artifact; p_expected_wire_sha256 (an
-- externally recorded artifact digest) must then match them. Without received
-- bytes, no original-byte digest is claimed: only a 'generated' artifact is
-- recorded and it is labelled as such. If the body cannot be reproduced
-- exactly (for example a timestamp written with a non-UTC offset), adoption
-- is refused and the row stays a plain v1 snapshot.
CREATE FUNCTION catalog_store.adopt_v1_catalog_snapshot(
    p_snapshot_id text,
    p_received_bytes bytea DEFAULT NULL,
    p_expected_wire_sha256 text DEFAULT NULL)
RETURNS jsonb
LANGUAGE plpgsql
AS $$
DECLARE
    s ai_builder.catalog_snapshots%ROWTYPE;
    v_refs jsonb;
    v_digest text;
    v_created boolean := false;
BEGIN
    PERFORM catalog_store.begin_publish();
    SELECT * INTO s FROM ai_builder.catalog_snapshots WHERE id = p_snapshot_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'catalog_store: catalog snapshot % does not exist', p_snapshot_id
            USING ERRCODE = 'no_data_found';
    END IF;
    IF p_expected_wire_sha256 IS NOT NULL AND (p_received_bytes IS NULL
            OR encode(sha256(p_received_bytes), 'hex') <> p_expected_wire_sha256) THEN
        RAISE EXCEPTION 'catalog_store: received bytes for % are missing or do not match the expected digest',
            p_snapshot_id
            USING ERRCODE = 'data_exception';
    END IF;
    v_digest := encode(sha256(convert_to(s.body::text, 'UTF8')), 'hex');

    IF NOT EXISTS (SELECT 1 FROM catalog_store.snapshot_publications WHERE snapshot_id = p_snapshot_id) THEN
        IF s.body ->> 'id' IS DISTINCT FROM s.id
           OR (s.body ->> 'revision') IS DISTINCT FROM s.revision::text
           OR s.body ->> 'captured_at' IS DISTINCT FROM catalog_store.v1_timestamp(s.captured_at) THEN
            RAISE EXCEPTION 'catalog_store: snapshot % columns disagree with its body or use a non-canonical captured_at',
                p_snapshot_id
                USING ERRCODE = 'data_exception';
        END IF;
        v_refs := catalog_store.import_v1_catalog_snapshot(s.body);
        INSERT INTO catalog_store.snapshot_publications
            (snapshot_id, revision, captured_at, contract_version, item_count, body_jsonb_sha256)
        VALUES (s.id, s.revision, s.captured_at, 'ai-builder-contract-v1@1.0.0',
                jsonb_array_length(v_refs), v_digest);
        INSERT INTO catalog_store.snapshot_members (snapshot_id, ordinal, item_id, version)
        SELECT s.id, o, r ->> 'id', r ->> 'version'
        FROM jsonb_array_elements(v_refs) WITH ORDINALITY AS t (r, o);
        IF NOT catalog_store.verify_v1_catalog_snapshot(s.id) THEN
            RAISE EXCEPTION 'catalog_store: snapshot % cannot be reproduced exactly; not adopted', s.id
                USING ERRCODE = 'data_exception';
        END IF;
        PERFORM catalog_store.record_wire_artifact('catalog_snapshot', s.id, s.revision::text,
            'generated', convert_to(s.body::text, 'UTF8'));
        v_created := true;
    END IF;

    IF p_received_bytes IS NOT NULL THEN
        PERFORM catalog_store.record_wire_artifact('catalog_snapshot', s.id, s.revision::text,
            'received', p_received_bytes);
    END IF;
    RETURN catalog_store.publish_result('catalog_snapshot', s.id, s.revision::text, v_digest, v_created);
END
$$;
