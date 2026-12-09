-- ridescore — Databricks Free Edition capability check (see docs/adr/0001-capacidades-da-plataforma.md)
-- Run each statement in order on a serverless SQL warehouse. Idempotent; cleans up
-- everything it creates under ridescore_dev.ops except the catalogs and the schema.

-- [1] Multiple catalogs (default storage)
CREATE CATALOG IF NOT EXISTS ridescore_dev COMMENT 'ridescore — development';
CREATE CATALOG IF NOT EXISTS ridescore_prod COMMENT 'ridescore — production';
CREATE SCHEMA IF NOT EXISTS ridescore_dev.ops;

-- [2] Column mask
CREATE OR REPLACE TABLE ridescore_dev.ops._capcheck (id INT, cpf STRING, region STRING);
INSERT INTO ridescore_dev.ops._capcheck VALUES (1, '12345678901', 'south'), (2, '10987654321', 'north');
CREATE OR REPLACE FUNCTION ridescore_dev.ops._mask_cpf(cpf STRING) RETURNS STRING
  RETURN CASE WHEN is_member('admins') THEN cpf ELSE '***' END;
ALTER TABLE ridescore_dev.ops._capcheck ALTER COLUMN cpf SET MASK ridescore_dev.ops._mask_cpf;
SELECT * FROM ridescore_dev.ops._capcheck;

-- [3] Row filter
CREATE OR REPLACE FUNCTION ridescore_dev.ops._region_filter(region STRING) RETURNS BOOLEAN
  RETURN region = 'south';
ALTER TABLE ridescore_dev.ops._capcheck SET ROW FILTER ridescore_dev.ops._region_filter ON (region);
SELECT * FROM ridescore_dev.ops._capcheck;

-- [4] Column tags
-- 'pii' is a governed tag: allowed values are fixed (email_address, phone_number, credit_card, ssn)
ALTER TABLE ridescore_dev.ops._capcheck ALTER COLUMN cpf SET TAGS ('pii' = 'ssn');

-- [5] ABAC policy (tag-based)
CREATE OR REPLACE POLICY _capcheck_pii_policy ON SCHEMA ridescore_dev.ops
  COLUMN MASK ridescore_dev.ops._mask_cpf
  TO `account users`
  FOR TABLES
  MATCH COLUMNS has_tag_value('pii', 'ssn') AS c ON COLUMN c;
DROP POLICY _capcheck_pii_policy ON SCHEMA ridescore_dev.ops;

-- [6] System tables
SELECT 1 FROM system.access.audit LIMIT 1;
SELECT 1 FROM system.lakeflow.jobs LIMIT 1;
SELECT 1 FROM system.billing.usage LIMIT 1;

-- [7] Group membership functions (workspace-local groups are NOT UC principals in Free Edition)
SELECT is_member('admins') AS in_ws_admins, is_account_group_member('admins') AS in_acct_admins;

-- Cleanup
DROP TABLE IF EXISTS ridescore_dev.ops._capcheck;
DROP FUNCTION IF EXISTS ridescore_dev.ops._mask_cpf;
DROP FUNCTION IF EXISTS ridescore_dev.ops._region_filter;

-- CLI checks (not SQL), run with --profile <your-profile>:
--   databricks tag-policies create-tag-policy <key> --json '{"values":[{"name":"pii"}]}'  (then delete-tag-policy)
--   databricks secrets create-scope ridescore
--   databricks service-principals create --display-name <name>; service-principal-secrets-proxy create <id>
--   GRANT USE CATALOG ON CATALOG ridescore_dev TO `<sp-application-id>`  (works; workspace groups do not)
