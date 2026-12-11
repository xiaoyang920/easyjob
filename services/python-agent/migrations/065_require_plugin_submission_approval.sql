INSERT IGNORE INTO agent_mcp_plugin_submission(plugin_id,owner_id,proposal)
SELECT p.plugin_id,COALESCE(p.owner_id,0),JSON_OBJECT(
    'name',p.name,'description',p.description,'endpoint',p.endpoint,'authMode',p.auth_mode,
    'authHeader',p.auth_header,'existingConnector',TRUE,'personal',p.personal,
    'restoreListing',COALESCE(shop.listed,FALSE),
    'skill',IF(p.skill_name IS NULL,NULL,JSON_OBJECT('name',p.skill_name,
        'description',p.skill_description,'instructions',p.skill_instructions)))
FROM agent_mcp_plugin p
LEFT JOIN agent_plugin_shop_product shop ON shop.plugin_id=p.plugin_id;

INSERT IGNORE INTO agent_mcp_plugin_submission(plugin_id,owner_id,proposal)
VALUES ('github',0,JSON_OBJECT('name','GitHub 仓库资料','description','平台内置 GitHub 连接器','builtin',TRUE));

UPDATE agent_plugin_shop_product p
LEFT JOIN agent_mcp_plugin_submission s ON s.plugin_id=p.plugin_id AND s.status='approved'
SET p.listed=FALSE WHERE s.plugin_id IS NULL AND p.listed=TRUE;
