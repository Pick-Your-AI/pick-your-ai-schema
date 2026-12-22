-- Reverts 0001 (and the data loaded by 0002/0003). v1 tables are untouched.
DROP TABLE IF EXISTS legacy_value_mapping;
DROP TABLE IF EXISTS rate_meter;
DROP TABLE IF EXISTS currency;
DROP TABLE IF EXISTS region;
DROP TABLE IF EXISTS catalog_license_assertion;
DROP TABLE IF EXISTS license_expression_term;
DROP TABLE IF EXISTS license_expression;
DROP TABLE IF EXISTS license;
DROP TABLE IF EXISTS catalog_organization_link;
DROP TABLE IF EXISTS organization_alias;
DROP TABLE IF EXISTS organization;
