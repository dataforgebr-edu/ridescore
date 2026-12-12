-- ridescore — one-time setup: create the environment catalogs (default storage).
-- Schemas, volumes and jobs are managed by the asset bundle; do not create them here.
CREATE CATALOG IF NOT EXISTS ridescore_dev COMMENT 'ridescore — development';
CREATE CATALOG IF NOT EXISTS ridescore_prod COMMENT 'ridescore — production';
