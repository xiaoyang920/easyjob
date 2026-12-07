"""Review user MCP submissions before granting access or publishing a shop product."""
import json
from uuid import uuid4

from fastapi import HTTPException

from app.services.mcp_plugins import endpoint_url, mcp_directory

MAX_PENDING_SUBMISSIONS = 5


class PluginSubmissions:
    def __init__(self, directory=mcp_directory):
        self.directory = directory
        self.db = directory.db

    @staticmethod
    def view(row):
        proposal = row['proposal']
        if isinstance(proposal, (str, bytes)):
            proposal = json.loads(proposal)
        return {'id': row['plugin_id'], 'status': row['status'],
                'reviewNote': row['review_note'] or '', **proposal}

    async def mine(self, uid):
        rows = await self.db.fetch_all(
            """SELECT plugin_id,status,review_note,proposal FROM agent_mcp_plugin_submission
               WHERE owner_id=:uid ORDER BY created_at DESC,plugin_id DESC LIMIT 50""", {'uid': uid})
        return [self.view(row) for row in rows]

    async def queue(self, uid, page):
        await self.directory.require_admin(uid)
        rows = await self.db.fetch_all(
            """SELECT plugin_id,status,review_note,proposal FROM agent_mcp_plugin_submission
               WHERE status='pending' ORDER BY created_at,plugin_id LIMIT 30 OFFSET :offset""",
            {'offset': (page - 1) * 30})
        return [self.view(row) for row in rows]

    async def submit(self, uid, body):
        proposal = body.model_dump(by_alias=True)
        try:
            proposal['endpoint'] = str(endpoint_url(body.endpoint))
        except ValueError:
            raise HTTPException(422, '请输入合法的公网 HTTPS MCP 地址') from None
        plugin_id = 'submitted_' + uuid4().hex[:24]
        async with self.db.transaction():
            # The upsert holds an exclusive row lock until commit, including when the row already exists.
            await self.db.execute(
                """INSERT INTO agent_mcp_plugin_submitter(owner_id) VALUES(:uid)
                   ON DUPLICATE KEY UPDATE owner_id=owner_id""", {'uid': uid})
            pending = await self.db.fetch_val(
                """SELECT COUNT(*) FROM agent_mcp_plugin_submission
                   WHERE owner_id=:uid AND status='pending'""", {'uid': uid})
            if pending >= MAX_PENDING_SUBMISSIONS:
                raise HTTPException(429, f'最多同时有 {MAX_PENDING_SUBMISSIONS} 条待审核的插件提交')
            await self.db.execute(
                """INSERT INTO agent_mcp_plugin_submission(plugin_id,owner_id,proposal)
                   VALUES(:id,:uid,:proposal)""",
                {'id': plugin_id, 'uid': uid, 'proposal': json.dumps(proposal, ensure_ascii=False)})
        return {'id': plugin_id, 'status': 'pending'}

    async def pending(self, plugin_id, *, lock=False):
        sql = 'SELECT * FROM agent_mcp_plugin_submission WHERE plugin_id=:id'
        row = await self.db.fetch_one(sql + (' FOR UPDATE' if lock else ''), {'id': plugin_id})
        if not row or row['status'] != 'pending':
            raise HTTPException(409, '该提交已处理或不存在')
        return row

    async def review(self, uid, plugin_id, body):
        await self.directory.require_admin(uid)
        row = await self.pending(plugin_id)
        proposal = self.view(row)
        if body.decision == 'approve':
            endpoint, tools = await self.directory.reviewed_tools(proposal['endpoint'], body.fingerprint, body.tool_names)
        async with self.db.transaction():
            await self.directory.require_admin(uid)
            row = await self.pending(plugin_id, lock=True)
            if body.decision == 'approve':
                await self.approve(uid, plugin_id, row['owner_id'], proposal, endpoint, tools)
            await self.db.execute(
                """UPDATE agent_mcp_plugin_submission SET status=:status,review_note=:note,
                   reviewed_by=:uid,reviewed_at=UTC_TIMESTAMP(6) WHERE plugin_id=:id""",
                {'id': plugin_id, 'uid': uid, 'note': body.note,
                 'status': 'approved' if body.decision == 'approve' else 'rejected'})

    async def approve(self, uid, plugin_id, owner_id, proposal, endpoint, tools):
        skill = proposal.get('skill') or {}
        common = {'id': plugin_id, 'owner': owner_id, 'name': proposal['name'], 'description': proposal['description']}
        await self.db.execute(
            """INSERT INTO agent_mcp_plugin(plugin_id,owner_id,name,description,endpoint,tools_json,updated_by,
               skill_name,skill_description,skill_instructions)
               VALUES(:id,:owner,:name,:description,:endpoint,:tools,:uid,:skill_name,:skill_description,:skill_instructions)""",
            {**common, 'endpoint': endpoint, 'tools': tools, 'uid': uid, 'skill_name': skill.get('name'),
             'skill_description': skill.get('description'), 'skill_instructions': skill.get('instructions')})
        if marketplace := proposal.get('marketplace'):
            await self.db.execute(
                """INSERT INTO agent_plugin_shop_product(plugin_id,author_id,name,description,category,example,coin_price)
                   VALUES(:id,:owner,:name,:description,:category,:example,:coinPrice)""",
                {**common, **marketplace})


plugin_submissions = PluginSubmissions()
