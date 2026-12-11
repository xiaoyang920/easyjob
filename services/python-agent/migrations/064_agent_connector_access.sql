ALTER TABLE agent_mcp_plugin ADD COLUMN auth_mode VARCHAR(12) NOT NULL DEFAULT 'none';
ALTER TABLE agent_mcp_plugin ADD COLUMN auth_header VARCHAR(64) NULL;
ALTER TABLE agent_mcp_plugin ADD COLUMN personal BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE agent_plugin_connection ADD COLUMN skill_enabled BOOLEAN NOT NULL DEFAULT TRUE;
