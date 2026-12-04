CREATE TABLE IF NOT EXISTS agent_plugin_connection (
    user_id BIGINT NOT NULL,
    plugin_id VARCHAR(40) NOT NULL,
    enabled BOOLEAN NOT NULL DEFAULT FALSE,
    connection_version CHAR(32) NULL,
    key_id VARCHAR(40) NULL,
    credentials VARBINARY(8192) NULL,
    expires_at DATETIME(6) NULL,
    oauth_state_hash CHAR(64) NULL,
    oauth_verifier CHAR(64) NULL,
    oauth_expires_at DATETIME(6) NULL,
    PRIMARY KEY (user_id, plugin_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
