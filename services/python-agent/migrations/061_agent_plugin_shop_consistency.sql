CREATE TABLE IF NOT EXISTS agent_mcp_plugin_submitter (
    owner_id BIGINT NOT NULL PRIMARY KEY
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE INDEX ix_plugin_submission_owner_status ON agent_mcp_plugin_submission (owner_id, status);

UPDATE agent_plugin_shop_product p
JOIN agent_mcp_plugin m ON m.plugin_id = p.plugin_id
SET p.name = m.name, p.description = m.description, p.listed = m.published
WHERE p.plugin_id <> 'github';

INSERT IGNORE INTO plugin_shop_order (user_id, plugin_id, order_id, coin_price)
SELECT c.user_id, p.plugin_id, UUID(), 0
FROM agent_plugin_connection c
JOIN agent_plugin_shop_product p ON p.plugin_id = c.plugin_id
WHERE c.plugin_id = 'github';
