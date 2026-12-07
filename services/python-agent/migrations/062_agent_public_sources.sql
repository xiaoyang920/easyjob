CREATE TABLE IF NOT EXISTS agent_public_source (
    conversation_id BIGINT NOT NULL,
    user_id BIGINT NOT NULL,
    source_key CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    run_id CHAR(36) CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci NOT NULL,
    task_id VARCHAR(40) NOT NULL,
    observed_at DATETIME(6) NOT NULL,
    expires_at DATETIME(6) DEFAULT NULL,
    source_version CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    directory_json JSON NOT NULL,
    result_json JSON NOT NULL,
    PRIMARY KEY (conversation_id, source_key),
    KEY ix_agent_public_source_recent (conversation_id, user_id, observed_at DESC, source_key),
    CONSTRAINT fk_agent_public_source_run FOREIGN KEY (run_id) REFERENCES agent_run(run_id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;
