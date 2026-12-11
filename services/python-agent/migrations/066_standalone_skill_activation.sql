CREATE TABLE IF NOT EXISTS agent_skill_activation (
    user_id BIGINT NOT NULL,
    skill_id VARCHAR(40) NOT NULL,
    PRIMARY KEY (user_id, skill_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
