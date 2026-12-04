-- Pick Your AI catalog storage: DRAFT for review (internal-discussion #41).
-- File 030: price rates, compatibility rules and kind-level dependency edges.
--
-- v1 publishes these inside pricebook, ruleset and dependency-graph documents
-- whose members have only a logical id. Storage adds a positive revision per
-- logical id so a changed rate, rule or edge is a new row, and a published row
-- never changes.

-- Price rates. amount keeps the exact v1 decimal string (scale included);
-- amount_numeric is derived for range queries and sorting. No currency
-- conversion or region fallback is implied. Extension points for #42:
-- currency and region become references to their registries.
CREATE TABLE catalog_store.price_rates (
    id text NOT NULL CHECK (id ~ '^[a-z][a-z0-9._:-]{2,119}$'),
    rate_revision integer NOT NULL CHECK (rate_revision >= 1),
    catalog_item_id text NOT NULL,
    catalog_item_version text NOT NULL,
    meter text NOT NULL CHECK (meter IN (
        'input_tokens_1m', 'output_tokens_1m', 'cached_input_tokens_1m',
        'embedding_tokens_1m', 'request', 'gpu_hour', 'cpu_hour',
        'storage_gb_month', 'vector_gb_month', 'agent_run', 'seat_month',
        'license_month', 'one_time')),
    region text,
    amount text NOT NULL CHECK (amount ~ '^(0|[1-9][0-9]*)(\.[0-9]{1,12})?$'),
    amount_numeric numeric GENERATED ALWAYS AS (amount::numeric) STORED,
    currency text NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
    valid_from timestamptz NOT NULL,
    valid_until timestamptz CHECK (valid_until IS NULL OR valid_until > valid_from),
    provenance_source_id text REFERENCES catalog_store.sources (id),
    provenance_source_uri text,
    provenance_checked_at timestamptz NOT NULL,
    provenance_verification_status text NOT NULL CHECK (provenance_verification_status IN
        ('verified', 'user_supplied', 'estimated', 'unverified')),
    provenance_notes text,
    conditions text[] CHECK (conditions IS NULL OR array_position(conditions, NULL) IS NULL),
    price_type text NOT NULL CHECK (price_type IN ('list', 'contract', 'estimate')),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (id, rate_revision),
    FOREIGN KEY (catalog_item_id, catalog_item_version)
        REFERENCES catalog_store.item_versions (item_id, version)
);

CREATE INDEX price_rates_item_idx
    ON catalog_store.price_rates (catalog_item_id, catalog_item_version, meter, region, valid_from);

CREATE TRIGGER price_rates_guard_published
    BEFORE UPDATE OR DELETE ON catalog_store.price_rates
    FOR EACH ROW EXECUTE FUNCTION catalog_store.guard_published(
        'pricebook_members', 'id', 'rate_revision', 'rate_id', 'rate_revision');

-- Compatibility rules. Expressions stay JSONB: they are trees evaluated by the
-- service and are never queried column by column. affected_kinds is
-- normalized into a child table so "which rules affect kind X" is a join.
CREATE TABLE catalog_store.rules (
    id text NOT NULL CHECK (id ~ '^[a-z][a-z0-9._:-]{2,119}$'),
    rule_revision integer NOT NULL CHECK (rule_revision >= 1),
    severity text NOT NULL CHECK (severity IN ('error', 'warning', 'info')),
    applies_when jsonb NOT NULL CHECK (jsonb_typeof(applies_when) = 'object'),
    assert_expression jsonb NOT NULL CHECK (jsonb_typeof(assert_expression) = 'object'),
    on_unknown text NOT NULL CHECK (on_unknown IN ('block', 'review', 'defer')),
    message text NOT NULL CHECK (char_length(message) >= 1),
    remediation text NOT NULL CHECK (char_length(remediation) >= 1),
    owner text CHECK (owner IS NULL OR char_length(owner) >= 1),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (id, rule_revision)
);

CREATE TRIGGER rules_guard_published
    BEFORE UPDATE OR DELETE ON catalog_store.rules
    FOR EACH ROW EXECUTE FUNCTION catalog_store.guard_published(
        'ruleset_members', 'id', 'rule_revision', 'rule_id', 'rule_revision');

CREATE TABLE catalog_store.rule_affected_kinds (
    rule_id text NOT NULL,
    rule_revision integer NOT NULL,
    ordinal integer NOT NULL CHECK (ordinal >= 1),
    kind text NOT NULL REFERENCES catalog_store.kind_registry (kind),
    PRIMARY KEY (rule_id, rule_revision, ordinal),
    UNIQUE (rule_id, rule_revision, kind),
    FOREIGN KEY (rule_id, rule_revision) REFERENCES catalog_store.rules (id, rule_revision)
);

CREATE INDEX rule_affected_kinds_kind_idx ON catalog_store.rule_affected_kinds (kind);

CREATE TRIGGER rule_affected_kinds_guard_published
    BEFORE INSERT OR UPDATE OR DELETE ON catalog_store.rule_affected_kinds
    FOR EACH ROW EXECUTE FUNCTION catalog_store.guard_published(
        'ruleset_members', 'rule_id', 'rule_revision', 'rule_id', 'rule_revision');

-- Kind-level dependency edges (the v1 invalidation graph).
CREATE TABLE catalog_store.dependency_edges (
    id text NOT NULL CHECK (id ~ '^[a-z][a-z0-9._:-]{2,119}$'),
    edge_revision integer NOT NULL CHECK (edge_revision >= 1),
    dependent_kind text NOT NULL REFERENCES catalog_store.kind_registry (kind),
    depends_on_kind text NOT NULL REFERENCES catalog_store.kind_registry (kind),
    relationship text NOT NULL CHECK (relationship IN ('requires', 'constrains', 'informs', 'produces')),
    activation text NOT NULL CHECK (activation IN (
        'always', 'self_hosted', 'non_api', 'rag_enabled', 'agents_enabled',
        'fine_tuning_enabled', 'if_selected', 'production_only')),
    rationale text NOT NULL CHECK (char_length(rationale) >= 1),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (id, edge_revision)
);

CREATE INDEX dependency_edges_kinds_idx
    ON catalog_store.dependency_edges (depends_on_kind, dependent_kind);

CREATE TRIGGER dependency_edges_guard_published
    BEFORE UPDATE OR DELETE ON catalog_store.dependency_edges
    FOR EACH ROW EXECUTE FUNCTION catalog_store.guard_published(
        'graph_members', 'id', 'edge_revision', 'edge_id', 'edge_revision');
