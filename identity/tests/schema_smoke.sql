-- PostgreSQL 15+ smoke test for identity/schema.sql. Run in a throwaway database:
--   psql -X -v ON_ERROR_STOP=1 -d <scratch db> -f identity/tests/schema_smoke.sql   (from the repo root)
-- Exits non-zero if a valid row is refused or an invalid row is accepted.
\set ON_ERROR_STOP 1
\i identity/schema.sql
INSERT INTO pya_identity.namespace VALUES ('cat', 'research', 'catalog'), ('dataset', 'datasets', 'dataset');
INSERT INTO pya_identity.entity (id, namespace, kind) VALUES
  ('cat.cpu.amd-epyc-9555', 'cat', 'cpu'),
  ('cat.accelerator.nvidia-rtx-pro-6000-blackwell-workstation', 'cat', 'accelerator'),
  ('dataset.synthetic-example-corpus', 'dataset', 'dataset');
INSERT INTO pya_identity.entity_version VALUES ('dataset.synthetic-example-corpus', '1.0.0');
INSERT INTO pya_identity.alias VALUES
  ('hardware.slug', 'amd-epyc-9555', 'mapped', 'kind_prefix', 'cat.cpu.amd-epyc-9555', NULL, 'hardware', '27969803ab491435f59d1fb87a26ff5d9edea21d', 'catalog/proposed/cpu/amd-epyc-9555.json'),
  ('datasets.version_id', 'dataset.synthetic-example-corpus@1.0.0', 'mapped', 'at_version', 'dataset.synthetic-example-corpus', '1.0.0', 'datasets', '7b4622c874113367c0c4f4acbdd557ed44414c50', 'examples/synthetic-dataset-record.json'),
  ('pipeline.urn', 'urn:pya:synthetic:hardware:synthetic-hardware:1', 'pending_review', 'alias_only', NULL, NULL, 'catalog-pipeline', 'a568ef2ebe4035175c51f2fee521a630981cc39a', 'examples/synthetic-hardware.json');
-- A shared external identifier on two entities is allowed (review signal, not a merge).
INSERT INTO pya_identity.external_identifier VALUES
  ('cat.cpu.amd-epyc-9555', NULL, 'url', 'example', 'x', NULL),
  ('cat.accelerator.nvidia-rtx-pro-6000-blackwell-workstation', NULL, 'url', 'example', 'x', NULL);

DO $$
DECLARE
  stmt text;
  bad text[] := ARRAY[
    $q$INSERT INTO pya_identity.entity VALUES ('dataset.x@1', 'dataset', 'dataset')$q$,
    $q$INSERT INTO pya_identity.entity VALUES ('cat.gpu.x', 'cat', 'cpu')$q$,
    $q$INSERT INTO pya_identity.entity VALUES ('cat.cpu.' || repeat('a', 115), 'cat', 'cpu')$q$,
    $q$INSERT INTO pya_identity.entity VALUES ('app:foo', 'cat', 'cpu')$q$,
    $q$INSERT INTO pya_identity.entity VALUES ('dataset.y', 'cat', 'cpu')$q$,
    $q$INSERT INTO pya_identity.alias VALUES ('s', 'v', 'mapped', 'r', NULL, NULL, 'r', '27969803ab491435f59d1fb87a26ff5d9edea21d', 'p')$q$,
    $q$INSERT INTO pya_identity.alias VALUES ('s', 'v', 'pending_review', 'r', 'cat.cpu.amd-epyc-9555', NULL, 'r', '27969803ab491435f59d1fb87a26ff5d9edea21d', 'p')$q$,
    $q$INSERT INTO pya_identity.alias VALUES ('s', 'v', 'mapped', 'r', 'dataset.synthetic-example-corpus', '9.9', 'r', '27969803ab491435f59d1fb87a26ff5d9edea21d', 'p')$q$,
    $q$INSERT INTO pya_identity.alias VALUES ('hardware.slug', 'amd-epyc-9555', 'mapped', 'r', 'cat.cpu.amd-epyc-9555', NULL, 'r', '27969803ab491435f59d1fb87a26ff5d9edea21d', 'p')$q$,
    $q$INSERT INTO pya_identity.external_identifier VALUES ('cat.cpu.amd-epyc-9555', NULL, 'url', 'example', 'x', NULL)$q$,
    $q$INSERT INTO pya_identity.entity_version VALUES ('dataset.synthetic-example-corpus', 'a b')$q$,
    $q$INSERT INTO pya_identity.redirect VALUES ('cat.cpu.amd-epyc-9555', 'cat.cpu.amd-epyc-9555', 'x')$q$
  ];
BEGIN
  FOREACH stmt IN ARRAY bad LOOP
    BEGIN
      EXECUTE stmt;
      RAISE EXCEPTION 'accepted invalid row: %', stmt USING ERRCODE = 'P0001';
    EXCEPTION
      WHEN check_violation OR foreign_key_violation OR unique_violation OR not_null_violation THEN NULL;
    END;
  END LOOP;
  RAISE NOTICE 'schema smoke: % invalid rows rejected', array_length(bad, 1);
END $$;
