CREATE TABLE IF NOT EXISTS agent_mcp_plugin (
    plugin_id VARCHAR(40) NOT NULL,
    name VARCHAR(80) NOT NULL,
    description VARCHAR(240) NOT NULL,
    endpoint VARCHAR(512) NOT NULL,
    tools_json JSON NOT NULL,
    version BIGINT NOT NULL DEFAULT 1,
    published BOOLEAN NOT NULL DEFAULT TRUE,
    updated_by BIGINT NOT NULL,
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    PRIMARY KEY (plugin_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS agent_mcp_plugin_user (
    plugin_id VARCHAR(40) NOT NULL,
    user_id BIGINT NOT NULL,
    PRIMARY KEY (plugin_id, user_id),
    KEY ix_agent_mcp_plugin_user_owner (user_id, plugin_id),
    CONSTRAINT fk_agent_mcp_plugin_user_plugin FOREIGN KEY (plugin_id) REFERENCES agent_mcp_plugin(plugin_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
