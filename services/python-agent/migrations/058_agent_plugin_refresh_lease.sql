ALTER TABLE agent_plugin_connection ADD COLUMN refresh_attempt CHAR(32) NULL;
ALTER TABLE agent_plugin_connection ADD COLUMN refresh_until DATETIME(6) NULL;
