INSERT IGNORE INTO agent_mcp_plugin_submission(plugin_id,owner_id,proposal)
VALUES ('qq_mail',0,JSON_OBJECT('name','QQ 邮箱',
        'description','搜索和阅读 QQ 邮箱收件箱，经确认后发送邮件。','builtin',TRUE));

INSERT IGNORE INTO agent_plugin_shop_product(plugin_id,name,description,category,example,coin_price,listed)
VALUES ('qq_mail','QQ 邮箱','搜索和阅读 QQ 邮箱收件箱，经确认后发送邮件。',
        '办公协同','找出最近的项目邮件，汇总需要跟进的事项。',0,FALSE);
