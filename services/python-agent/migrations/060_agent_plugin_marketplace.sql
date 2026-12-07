ALTER TABLE agent_mcp_plugin ADD COLUMN owner_id BIGINT NULL;

CREATE TABLE IF NOT EXISTS agent_mcp_plugin_submission (
    plugin_id VARCHAR(40) NOT NULL PRIMARY KEY,
    owner_id BIGINT NOT NULL,
    proposal JSON NOT NULL,
    status VARCHAR(12) NOT NULL DEFAULT 'pending',
    review_note VARCHAR(500) NULL,
    reviewed_by BIGINT NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    reviewed_at DATETIME(6) NULL,
    KEY ix_plugin_submission_owner (owner_id, created_at),
    KEY ix_plugin_submission_queue (status, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS agent_plugin_shop_product (
    plugin_id VARCHAR(40) NOT NULL PRIMARY KEY,
    author_id BIGINT NULL,
    name VARCHAR(80) NOT NULL,
    description VARCHAR(240) NOT NULL,
    category VARCHAR(40) NOT NULL,
    example VARCHAR(500) NOT NULL,
    coin_price INT UNSIGNED NOT NULL,
    listed BOOLEAN NOT NULL DEFAULT TRUE,
    KEY ix_plugin_shop_category (listed, category, plugin_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS plugin_shop_order (
    user_id BIGINT NOT NULL,
    plugin_id VARCHAR(40) NOT NULL,
    order_id CHAR(36) NOT NULL,
    coin_price INT UNSIGNED NOT NULL,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (user_id, plugin_id),
    UNIQUE KEY uq_plugin_shop_order (order_id),
    CONSTRAINT fk_plugin_shop_order_product FOREIGN KEY (plugin_id) REFERENCES agent_plugin_shop_product(plugin_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

INSERT IGNORE INTO agent_plugin_shop_product(plugin_id,name,description,category,example,coin_price)
VALUES ('github','GitHub 仓库资料','读取已授权仓库的 Issue 和 PR，整理周报或确认后创建 Issue。',
        '开发工具','把指定仓库本周合并的 PR 整理成项目周报。',0);
