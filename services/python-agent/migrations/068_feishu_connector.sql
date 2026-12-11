CREATE TABLE IF NOT EXISTS agent_feishu_oauth_client (
    callback_hash CHAR(64) NOT NULL PRIMARY KEY,
    client_id VARCHAR(128) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

INSERT IGNORE INTO agent_mcp_plugin_submission(plugin_id,owner_id,proposal)
VALUES ('feishu',0,JSON_OBJECT('name','飞书',
        'description','搜索和读取授权范围内的飞书文档与消息。','builtin',TRUE));

INSERT IGNORE INTO agent_plugin_shop_product(plugin_id,name,description,category,example,coin_price,listed)
VALUES ('feishu','飞书','搜索和读取授权范围内的飞书文档与消息。',
        '办公协同','查找飞书里的项目周报，并整理成摘要。',0,FALSE);
