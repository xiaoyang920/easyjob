"""Review user MCP submissions before granting access or publishing a shop product."""
import json
from base64 import b64decode, b64encode
from io import BytesIO
from uuid import uuid4

from cryptography.exceptions import InvalidTag
from fastapi import HTTPException
from PIL import Image

from app.services.mcp_plugins import authorization_headers, credential_header, endpoint_url, mcp_directory, normalize_credential, preset_for
from app.services.plugins import PLUGIN_ID, TOOLS, CREATE_ISSUE, unseal
from app.services.qq_mail import QQ_MAIL_ID, NAME as QQ_MAIL_NAME, DESCRIPTION as QQ_MAIL_DESCRIPTION, TOOLS as MAIL_TOOLS
from app.services.feishu import FEISHU_ID, NAME as FEISHU_NAME, DESCRIPTION as FEISHU_DESCRIPTION, SCOPES as FEISHU_SCOPES

MAX_PENDING_SUBMISSIONS = 5
GITHUB_PROPOSAL = {'name': 'GitHub 仓库资料', 'description': '平台内置 GitHub 连接器', 'builtin': True}
QQ_MAIL_PROPOSAL = {'name': QQ_MAIL_NAME, 'description': QQ_MAIL_DESCRIPTION, 'builtin': True}
BUILTIN_PROPOSALS = {PLUGIN_ID: GITHUB_PROPOSAL, QQ_MAIL_ID: QQ_MAIL_PROPOSAL,
                     FEISHU_ID: {'name': FEISHU_NAME, 'description': FEISHU_DESCRIPTION, 'builtin': True}}
BUILTIN_TOOLS = {PLUGIN_ID: [*TOOLS, CREATE_ISSUE], QQ_MAIL_ID: list(MAIL_TOOLS),
                 FEISHU_ID: [label for _, label in FEISHU_SCOPES.values()]}

ICON_PREFIX = 'data:image/webp;base64,'
PNG_ICON_PREFIX = 'data:image/png;base64,'


def normalize_icon(icon):
    try:
        prefix, separator, encoded = icon.partition(',')
        image_format = {ICON_PREFIX[:-1]: 'WEBP', PNG_ICON_PREFIX[:-1]: 'PNG'}.get(prefix)
        if not separator or not image_format:
            raise ValueError()
        image_bytes = b64decode(encoded, validate=True)
        with Image.open(BytesIO(image_bytes), formats=[image_format]) as image:
            if max(image.size) > 128 or getattr(image, 'n_frames', 1) != 1:
                raise ValueError()
            output = BytesIO()
            image.convert('RGBA').save(output, 'WEBP', quality=85)
        return ICON_PREFIX + b64encode(output.getvalue()).decode('ascii')
    except (ValueError, OSError, Image.DecompressionBombError):
        raise HTTPException(422, '无法读取插件图标，请重新选择图片') from None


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

    async def mine(self, uid, *, skills=False):
        kind = "LIKE" if skills else "NOT LIKE"
        rows = await self.db.fetch_all(
            f"""SELECT plugin_id,status,review_note,proposal FROM agent_mcp_plugin_submission
                WHERE owner_id=:uid AND plugin_id {kind} 'skill!_%' ESCAPE '!'
                ORDER BY created_at DESC,plugin_id DESC LIMIT 50""", {'uid': uid})
        return [self.view(row) for row in rows]

    async def queue(self, uid, page):
        await self.directory.require_admin(uid)
        rows = await self.db.fetch_all(
            """SELECT plugin_id,status,review_note,proposal FROM agent_mcp_plugin_submission
               WHERE status='pending' ORDER BY created_at,plugin_id LIMIT 30 OFFSET :offset""",
            {'offset': (page - 1) * 30})
        return [self.view(row) | ({'builtinTools': BUILTIN_TOOLS[row['plugin_id']]} if row['plugin_id'] in BUILTIN_TOOLS else {})
                for row in rows]

    async def submit_github(self):
        return await self.submit_builtin(PLUGIN_ID)

    async def submit_builtin(self, plugin_id):
        values = {'id': plugin_id, 'proposal': json.dumps(BUILTIN_PROPOSALS[plugin_id], ensure_ascii=False)}
        async with self.db.transaction():
            await self.db.execute('''INSERT IGNORE INTO agent_mcp_plugin_submission(plugin_id,owner_id,proposal)
                                     VALUES(:id,0,:proposal)''', values)
            await self.db.execute('''UPDATE agent_mcp_plugin_submission SET status='pending',review_note=NULL,
                                     reviewed_at=NULL,reviewed_by=NULL,created_at=UTC_TIMESTAMP(6)
                                     WHERE plugin_id=:id AND status='rejected' ''', {'id': plugin_id})
            return await self.db.fetch_val('SELECT status FROM agent_mcp_plugin_submission WHERE plugin_id=:id',
                                           {'id': plugin_id})

    async def reserve_submission(self, uid):
        await self.db.execute(
            """INSERT INTO agent_mcp_plugin_submitter(owner_id) VALUES(:uid)
               ON DUPLICATE KEY UPDATE owner_id=owner_id""", {'uid': uid})
        pending = await self.db.fetch_val(
            """SELECT COUNT(*) FROM agent_mcp_plugin_submission
               WHERE owner_id=:uid AND status='pending'""", {'uid': uid})
        if pending >= MAX_PENDING_SUBMISSIONS:
            raise HTTPException(429, f'最多同时有 {MAX_PENDING_SUBMISSIONS} 条待审核提交')

    async def insert_submission(self, uid, plugin_id, proposal):
        await self.db.execute(
            """INSERT INTO agent_mcp_plugin_submission(plugin_id,owner_id,proposal)
               VALUES(:id,:uid,:proposal)""",
            {'id': plugin_id, 'uid': uid, 'proposal': json.dumps(proposal, ensure_ascii=False)})

    async def submit_skill(self, uid, body):
        skill_id = 'skill_' + uuid4().hex[:24]
        skill = body.skill.model_dump()
        proposal = {'kind': 'skill', 'name': skill['name'], 'description': skill['description'],
                    'skill': skill, 'marketplace': body.marketplace.model_dump(by_alias=True) if body.marketplace else None}
        async with self.db.transaction():
            await self.reserve_submission(uid)
            await self.insert_submission(uid, skill_id, proposal)
        return {'id': skill_id, 'status': 'pending'}

    async def submit(self, uid, body):
        proposal = body.model_dump(by_alias=True, exclude={'review_credential'})
        if body.icon is not None:
            proposal['icon'] = normalize_icon(body.icon)
        credential_header(body.auth_mode, body.auth_header)
        try:
            proposal['endpoint'] = str(endpoint_url(body.endpoint))
        except ValueError:
            raise HTTPException(422, '请输入合法的公网 HTTPS MCP 地址') from None
        token = None
        if body.review_credential:
            if body.marketplace or body.auth_mode == 'none':
                raise HTTPException(422, '审核凭据只用于需要鉴权的个人连接器')
            token = normalize_credential(body.auth_mode, body.review_credential.get_secret_value())
            authorization_headers(body.auth_mode, body.auth_header, token)
            if token in json.dumps(proposal, ensure_ascii=False):
                raise HTTPException(422, '请只在审核凭据字段填写密钥')
            proposal['hasReviewCredential'] = True
        preset = preset_for(proposal['endpoint'], body.auth_mode)
        plugin_id = 'submitted_' + uuid4().hex[:24]
        async with self.db.transaction():
            # The upsert holds an exclusive row lock until commit, including when the row already exists.
            await self.reserve_submission(uid)
            if preset and ((await self.directory.preset_reviews(uid)).get(preset) == 'pending' or any(
                    item['presetId'] == preset for item in await self.directory.user_catalog(uid))):
                raise HTTPException(409, '该连接器已有待审核提交或已经添加')
            await self.insert_submission(uid, plugin_id, proposal)
            if token is not None:
                await self.directory.store_token(uid, plugin_id, token)
        return {'id': plugin_id, 'status': 'pending'}

    async def pending(self, plugin_id, *, lock=False):
        sql = 'SELECT * FROM agent_mcp_plugin_submission WHERE plugin_id=:id'
        row = await self.db.fetch_one(sql + (' FOR UPDATE' if lock else ''), {'id': plugin_id})
        if not row or row['status'] != 'pending':
            raise HTTPException(409, '该提交已处理或不存在')
        return row

    @staticmethod
    def personal(proposal):
        return bool(proposal.get('personal')) if proposal.get('existingConnector') else not proposal.get('marketplace')

    async def review_token(self, row, proposal, reviewer_token):
        if not proposal.get('hasReviewCredential'):
            return reviewer_token.get_secret_value() if reviewer_token else None
        if reviewer_token:
            raise HTTPException(422, '此提交使用提交者提供的审核凭据')
        values = {'id': row['plugin_id'], 'owner': row['owner_id']}
        connection = await self.db.fetch_one('''SELECT credentials,key_id,connection_version FROM agent_plugin_connection
                                              WHERE plugin_id=:id AND user_id=:owner''', values)
        try:
            return unseal(row['owner_id'], connection, plugin_id=row['plugin_id'])['token']
        except (InvalidTag, KeyError, ValueError, TypeError):
            raise HTTPException(409, '审核凭据无法读取，请退回并请提交者重新提交') from None

    async def inspect(self, uid, plugin_id, body):
        await self.directory.require_admin(uid)
        row = await self.pending(plugin_id)
        proposal = self.view(row)
        if proposal.get('builtin'):
            raise HTTPException(422, '平台内置插件按固定工具清单审核')
        if proposal.get('kind') == 'skill':
            raise HTTPException(422, '独立技能按提交的正文审核。')
        token = await self.review_token(row, proposal, body.token)
        return await self.directory.inspect(uid, proposal['endpoint'], proposal.get('authMode', 'none'),
                                            proposal.get('authHeader'), token, allow_confirmed=self.personal(proposal))

    async def review(self, uid, plugin_id, body):
        await self.directory.require_admin(uid)
        row = await self.pending(plugin_id)
        proposal = self.view(row)
        builtin = plugin_id in BUILTIN_PROPOSALS and proposal.get('builtin') is True
        standalone = proposal.get('kind') == 'skill'
        if body.decision == 'approve' and not (builtin or standalone):
            if not body.fingerprint or not body.tool_names:
                raise HTTPException(422, '通过审核前需核对并选择工具')
            token = await self.review_token(row, proposal, body.token)
            endpoint, tools = await self.directory.reviewed_tools(
                proposal['endpoint'], body.fingerprint, body.tool_names, mode=proposal.get('authMode', 'none'),
                header=proposal.get('authHeader'), token=token, allow_confirmed=self.personal(proposal))
        async with self.db.transaction():
            await self.directory.require_admin(uid)
            row = await self.pending(plugin_id, lock=True)
            if body.decision == 'approve':
                if builtin:
                    await self.db.execute('UPDATE agent_plugin_shop_product SET listed=TRUE WHERE plugin_id=:id',
                                          {'id': plugin_id})
                elif standalone:
                    await self.publish_shop_product(plugin_id, row['owner_id'], proposal)
                else:
                    await self.approve(uid, plugin_id, row['owner_id'], proposal, endpoint, tools)
            if proposal.get('hasReviewCredential'):
                await self.db.execute('DELETE FROM agent_plugin_connection WHERE plugin_id=:id AND user_id=:owner',
                                      {'id': plugin_id, 'owner': row['owner_id']})
            await self.db.execute(
                """UPDATE agent_mcp_plugin_submission SET status=:status,review_note=:note,
                   reviewed_by=:uid,reviewed_at=UTC_TIMESTAMP(6) WHERE plugin_id=:id""",
                {'id': plugin_id, 'uid': uid, 'note': body.note,
                 'status': 'approved' if body.decision == 'approve' else 'rejected'})

    async def approve(self, uid, plugin_id, owner_id, proposal, endpoint, tools):
        skill = proposal.get('skill') or {}
        common = {'id': plugin_id, 'owner': owner_id, 'name': proposal['name'], 'description': proposal['description']}
        if proposal.get('existingConnector'):
            await self.db.execute('''UPDATE agent_mcp_plugin SET tools_json=:tools,version=version+1,published=TRUE,
                                     updated_by=:uid WHERE plugin_id=:id''', {'id': plugin_id, 'tools': tools, 'uid': uid})
            if proposal.get('restoreListing'):
                await self.db.execute('UPDATE agent_plugin_shop_product SET listed=TRUE WHERE plugin_id=:id', {'id': plugin_id})
            return
        await self.db.execute(
            """INSERT INTO agent_mcp_plugin(plugin_id,owner_id,name,description,endpoint,tools_json,updated_by,
               skill_name,skill_description,skill_instructions,auth_mode,auth_header,personal)
               VALUES(:id,:owner,:name,:description,:endpoint,:tools,:uid,:skill_name,:skill_description,:skill_instructions,
                      :auth_mode,:auth_header,:personal)""",
            {**common, 'endpoint': endpoint, 'tools': tools, 'uid': uid, 'skill_name': skill.get('name'),
             'skill_description': skill.get('description'), 'skill_instructions': skill.get('instructions'),
             'auth_mode': proposal.get('authMode', 'none'), 'auth_header': proposal.get('authHeader'),
             'personal': not bool(proposal.get('marketplace'))})
        await self.publish_shop_product(plugin_id, owner_id, proposal)

    async def publish_shop_product(self, plugin_id, owner_id, proposal):
        if marketplace := proposal.get('marketplace'):
            await self.db.execute(
                """INSERT INTO agent_plugin_shop_product(plugin_id,author_id,name,description,category,example,coin_price,icon)
                   VALUES(:id,:owner,:name,:description,:category,:example,:coinPrice,:icon)""",
                {'id': plugin_id, 'owner': owner_id, 'name': proposal['name'],
                 'description': proposal['description'], 'icon': proposal.get('icon'), **marketplace})


plugin_submissions = PluginSubmissions()
