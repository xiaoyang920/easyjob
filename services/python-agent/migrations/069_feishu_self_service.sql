ALTER TABLE agent_plugin_connection ADD COLUMN oauth_payload VARBINARY(8192) NULL,
    MODIFY COLUMN credentials VARBINARY(12288) NULL;
