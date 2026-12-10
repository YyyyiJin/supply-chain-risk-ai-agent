-- Read access for Tableau on Azure SQL (run in the project database as an
-- admin, after gold_views_tsql.sql).
--
-- Tableau connects with the team's shared read-only login, scrisk_reader
-- (created in PR #6). This script only lets it read the Gold views. Because
-- schema gold is owned by dbo, the same owner as the Silver tables, ownership
-- chaining lets the views read dbo tables without any extra grant on dbo.

GRANT SELECT ON SCHEMA::gold TO scrisk_reader;
DENY INSERT, UPDATE, DELETE, ALTER ON SCHEMA::gold TO scrisk_reader;
GO
