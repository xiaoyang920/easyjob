"""Access and prompt projection for independently reviewed skills."""
import json

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError
import yaml

from app.clients.mysql_client import db

SKILL_ID_PATTERN = r'^skill_[a-f0-9]{24}$'
MAX_LOADED_SKILLS = 3
SKILL_ROWS = """
    FROM agent_mcp_plugin_submission s
    LEFT JOIN plugin_shop_order o ON o.plugin_id=s.plugin_id AND o.user_id=:uid
    LEFT JOIN agent_skill_activation a ON a.skill_id=s.plugin_id AND a.user_id=:uid
    WHERE s.plugin_id LIKE 'skill!_%' ESCAPE '!' AND s.status='approved'
      AND (s.owner_id=:uid OR o.user_id IS NOT NULL)
"""


class StandaloneSkill(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True, strict=True)

    name: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=240)
    instructions: str = Field(min_length=1, max_length=8000)


def import_markdown(markdown):
    lines = markdown.lstrip('\ufeff').splitlines()
    if not lines or lines[0].strip() != '---':
        raise HTTPException(422, 'SKILL.md 顶部需要 YAML 区块，填写 name 和 description。')
    try:
        end = next(index for index, line in enumerate(lines[1:], 1) if line.strip() == '---')
        meta = yaml.safe_load('\n'.join(lines[1:end]))
        return StandaloneSkill(name=meta['name'], description=meta['description'],
                               instructions='\n'.join(lines[end + 1:]))
    except (StopIteration, KeyError, TypeError, yaml.YAMLError, ValidationError):
        raise HTTPException(422, '请检查 SKILL.md 的名称、简介和正文。正文最多 8000 字符。') from None


class StandaloneSkills:
    def __init__(self, database=db):
        self.db = database

    async def catalog(self, uid, *, enabled_only=False):
        sql = """SELECT s.plugin_id,
                 JSON_UNQUOTE(JSON_EXTRACT(s.proposal,'$.name')) AS name,
                 JSON_UNQUOTE(JSON_EXTRACT(s.proposal,'$.description')) AS description,
                 JSON_EXTRACT(s.proposal,'$.marketplace.category') IS NOT NULL AS is_public,
                 a.skill_id IS NOT NULL AS enabled""" + SKILL_ROWS
        if enabled_only:
            sql += ' AND a.skill_id IS NOT NULL'
        rows = await self.db.fetch_all(sql + ' ORDER BY s.plugin_id', {'uid': uid})
        return [{'id': row['plugin_id'], 'name': row['name'], 'description': row['description'],
                 'enabled': bool(row['enabled']), 'kind': 'standalone', 'public': bool(row['is_public'])}
                for row in rows]

    async def set_enabled(self, uid, skill_id, enabled):
        values = {'uid': uid, 'id': skill_id}
        if not await self.db.fetch_val('SELECT 1' + SKILL_ROWS + ' AND s.plugin_id=:id', values):
            raise HTTPException(404, '该技能尚未审核通过或当前账号未获取。')
        if enabled:
            await self.db.execute('''INSERT IGNORE INTO agent_skill_activation(user_id,skill_id)
                                     VALUES(:uid,:id)''', values)
        else:
            await self.db.execute('DELETE FROM agent_skill_activation WHERE user_id=:uid AND skill_id=:id', values)

    async def model_context(self, uid, loaded):
        if self.db is db and not db.is_connected:
            return {}
        items = await self.catalog(uid, enabled_only=True)
        if not items:
            return {}
        directory = [{key: item[key] for key in ('id', 'name', 'description')} for item in items]
        if not loaded:
            return {'available_standalone_skills': directory}
        values = {'uid': uid}
        for index, sid in enumerate(loaded[:MAX_LOADED_SKILLS]):
            values[f'skill_{index}'] = sid
        placeholders = ','.join(f':{key}' for key in values if key != 'uid')
        rows = await self.db.fetch_all(
            "SELECT s.plugin_id, JSON_EXTRACT(s.proposal,'$.skill') AS skill" + SKILL_ROWS
            + f' AND a.skill_id IS NOT NULL AND s.plugin_id IN ({placeholders}) ORDER BY s.plugin_id', values)
        return {'available_standalone_skills': directory,
                'loaded_standalone_skills': [dict(id=row['plugin_id'], **(json.loads(row['skill'])
                    if isinstance(row['skill'], (str, bytes)) else row['skill'])) for row in rows]}


standalone_skills = StandaloneSkills()
