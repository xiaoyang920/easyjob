ALTER TABLE agent_mcp_plugin ADD COLUMN skill_name VARCHAR(80) NULL;
ALTER TABLE agent_mcp_plugin ADD COLUMN skill_description VARCHAR(240) NULL;
ALTER TABLE agent_mcp_plugin ADD COLUMN skill_instructions TEXT NULL;
