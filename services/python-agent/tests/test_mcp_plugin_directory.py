import base64
import json
import socket
import sqlite3
from contextlib import asynccontextmanager
from io import BytesIO
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

import httpx
from fastapi import HTTPException
from mcp import types
from PIL import Image
from pydantic import ValidationError

from app.public_api import PluginReview, PluginReviewProbe, PluginSubmission, SkillSubmission
from app.services import mcp_plugins
from app.services.plugin_submissions import ICON_PREFIX, PluginSubmissions
from app.services.standalone_skills import StandaloneSkills, import_markdown

URL = 'https://tools.example.org/mcp'
SEARCH = {'name': 'search-docs', 'description': 'Find docs', 'eligible': True, 'schema': {
    'type': 'object', 'properties': {'query': {'type': 'string'}},
    'required': ['query'], 'additionalProperties': False,
}}
OTHER = {**SEARCH, 'name': 'unapproved'}


class CatalogDatabase:
    def __init__(self):
        self.connection = sqlite3.connect(':memory:', isolation_level=None)
        self.connection.row_factory = sqlite3.Row
        self.connection.create_function('JSON_UNQUOTE', 1, lambda value: value)
        self.connection.executescript("""
            CREATE TABLE user_info(user_id INTEGER PRIMARY KEY, role INTEGER, status INTEGER);
            INSERT INTO user_info VALUES (1,2,1),(2,1,1),(3,1,1),(4,2,0);
            CREATE TABLE agent_mcp_plugin(plugin_id TEXT PRIMARY KEY,name TEXT,description TEXT,endpoint TEXT,
                tools_json TEXT,updated_by INTEGER,version INTEGER DEFAULT 1,published BOOLEAN DEFAULT 1,
                skill_name TEXT,skill_description TEXT,skill_instructions TEXT,owner_id INTEGER,
                auth_mode TEXT DEFAULT 'none',auth_header TEXT,personal BOOLEAN DEFAULT 0);
            CREATE TABLE agent_mcp_plugin_user(plugin_id TEXT,user_id INTEGER,PRIMARY KEY(plugin_id,user_id));
            CREATE TABLE agent_plugin_connection(user_id INTEGER,plugin_id TEXT,connection_version TEXT,
                key_id TEXT,credentials BLOB,skill_enabled BOOLEAN DEFAULT 1,PRIMARY KEY(user_id,plugin_id));
            CREATE TABLE agent_mcp_plugin_submission(plugin_id TEXT PRIMARY KEY, owner_id INTEGER, proposal TEXT,
                status TEXT DEFAULT 'pending', review_note TEXT, reviewed_by INTEGER, reviewed_at TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE agent_mcp_plugin_submitter(owner_id INTEGER PRIMARY KEY);
            CREATE TABLE agent_plugin_shop_product(plugin_id TEXT PRIMARY KEY, author_id INTEGER, name TEXT,
                description TEXT, category TEXT, example TEXT, coin_price INTEGER, listed BOOLEAN DEFAULT 1, icon TEXT);
            CREATE TABLE plugin_shop_order(plugin_id TEXT,user_id INTEGER,PRIMARY KEY(plugin_id,user_id));
            CREATE TABLE agent_skill_activation(user_id INTEGER,skill_id TEXT,PRIMARY KEY(user_id,skill_id));
        """)

    def query(self, sql, values):
        sql = sql.removesuffix(' FOR UPDATE').replace('INSERT IGNORE', 'INSERT OR IGNORE')
        sql = sql.replace('UTC_TIMESTAMP(6)', 'CURRENT_TIMESTAMP')
        sql = sql.replace('ON DUPLICATE KEY UPDATE owner_id=owner_id', 'ON CONFLICT(owner_id) DO NOTHING')
        sql = sql.replace('ON DUPLICATE KEY UPDATE connection_version=',
                          'ON CONFLICT(user_id,plugin_id) DO UPDATE SET connection_version=')
        return self.connection.execute(sql, values or {})

    async def fetch_val(self, sql, values=None):
        row = self.query(sql, values).fetchone()
        return row[0] if row else None

    async def fetch_one(self, sql, values=None):
        return self.query(sql, values).fetchone()

    async def fetch_all(self, sql, values=None):
        return self.query(sql, values).fetchall()

    async def execute(self, sql, values=None):
        self.query(sql, values)

    @asynccontextmanager
    async def transaction(self):
        self.connection.execute('BEGIN')
        try:
            yield
        except BaseException:
            self.connection.rollback()
            raise
        else:
            self.connection.commit()


def body(remote, version=0, endpoint=URL, skill=None):
    return SimpleNamespace(endpoint=endpoint, name='Docs', description='Search documentation',
                           fingerprint=mcp_plugins.digest(endpoint, remote), expected_version=version,
                           tool_names=['search-docs'], skill=skill, token=None, auth_mode='none', auth_header=None)


def call(uid, grants=None, *, plugin_id='docs', tool='search-docs'):
    return {'user_id': uid, 'plugin_discoveries': grants or [],
            'current_task': {'tool_args': {'plugin_id': plugin_id, 'tool_name': tool, 'arguments_json': '{"query":"cache"}'}}}


class McpPluginDirectoryTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.database = CatalogDatabase()
        self.database.connection.executemany(
            "INSERT INTO agent_mcp_plugin_submission(plugin_id,owner_id,proposal,status) VALUES(?,0,'{}','approved')",
            [('docs',), ('releases',)])
        self.database.connection.executemany(
            "INSERT INTO agent_mcp_plugin(plugin_id,version,published,endpoint,tools_json) VALUES(?,0,FALSE,?,'[]')",
            [('docs', URL), ('releases', URL)])
        self.addCleanup(self.database.connection.close)
        self.fetch = AsyncMock(return_value=[SEARCH, OTHER])
        self.invoke = AsyncMock(return_value='Cache documentation')
        self.service = mcp_plugins.McpPluginDirectory(self.database, self.fetch, self.invoke)

    async def test_admin_permission_precedes_network_io(self):
        for user in (2, 4):
            with self.assertRaises(HTTPException) as error:
                await self.service.inspect(user, URL)
            self.assertEqual(403, error.exception.status_code)
        self.fetch.assert_not_awaited()

    async def test_personal_connector_must_be_reviewed_before_its_owner_connects_or_enables_it(self):
        from app.services.plugins import settings
        fake_key = base64.b64encode(b'x' * 32).decode()
        token = 'fixture-personal-token'
        review_token = 'fixture-review-token'
        self.enterContext(patch.object(settings, 'AGENT_PLUGIN_ACTIVE_KEY', 'test'))
        self.enterContext(patch.object(settings, 'AGENT_PLUGIN_KEYS_JSON', json.dumps({'test': fake_key})))
        self.fetch.return_value = [SEARCH]
        submissions = PluginSubmissions(self.service)
        proposal = PluginSubmission(endpoint=URL, name='Private docs', description='Read notes',
                                    auth_mode='api_key', auth_header='X-API-Key', review_credential=review_token)
        plugin_id = (await submissions.submit(2, proposal))['id']
        self.fetch.assert_not_awaited()
        self.assertEqual([], await self.service.user_catalog(2))
        with self.assertRaises(HTTPException):
            await submissions.review(1, plugin_id, PluginReview(decision='approve'))

        for call_before_approval in (self.service.set_enabled(2, plugin_id, True),
                                     self.service.reconnect(2, plugin_id, token),
                                     self.service.publish(1, plugin_id, body([SEARCH]))):
            with self.assertRaises(HTTPException):
                await call_before_approval
        self.fetch.assert_not_awaited()

        ciphertext = await self.database.fetch_val('SELECT credentials FROM agent_plugin_connection')
        self.assertNotIn(review_token.encode(), ciphertext)
        with self.assertRaises(HTTPException):
            await submissions.inspect(2, plugin_id, PluginReviewProbe())
        inspected = await submissions.inspect(1, plugin_id, PluginReviewProbe())
        self.fetch.assert_awaited_once_with(URL, headers={'X-API-Key': review_token}, allow_confirmed=True)
        await submissions.review(1, plugin_id, PluginReview(decision='approve',
                                   fingerprint=inspected['fingerprint'], tool_names=['search-docs']))
        self.assertIsNone(await self.database.fetch_val('SELECT credentials FROM agent_plugin_connection'))
        self.assertNotIn(review_token, json.dumps(await submissions.mine(2)))
        self.assertEqual([], await self.service.user_catalog(3))
        with patch.object(settings, 'AGENT_PLUGIN_ACTIVE_KEY', 'test'), \
                patch.object(settings, 'AGENT_PLUGIN_KEYS_JSON', json.dumps({'test': fake_key})):
            await self.service.reconnect(2, plugin_id, token)
            await self.service.set_enabled(2, plugin_id, True)
            ciphertext = await self.database.fetch_val('SELECT credentials FROM agent_plugin_connection')
            self.assertNotIn(token.encode(), ciphertext)
            ctx = call(2, plugin_id=plugin_id)
            grant = (await self.service.discover(ctx))['plugin_discovery']
            ctx.update(plugin_discoveries=[grant], run_id='run-2')
            self.assertEqual('tool_error', (await self.service.execute(ctx))['status'])
            self.invoke.assert_not_awaited()

            async def approved(_ctx, **operation):
                self.assertEqual(grant, operation['binding'])
                return await operation['dispatch']()

            self.invoke.return_value = 'Remote result'
            with patch.object(mcp_plugins, 'approved_write', side_effect=approved) as approval:
                result = await self.service.execute({**ctx, 'plugin_approval_node': True})
            self.assertEqual('succeeded', result['status'])
            approval.assert_awaited_once()
            self.invoke.assert_awaited_once_with(URL, 'search-docs', {'query': 'cache'}, headers={'X-API-Key': token})

            await self.service.disconnect(2, plugin_id)
            self.assertFalse((await self.service.user_catalog(2))[0]['connected'])

    async def test_preset_status_follows_submission_and_prevents_duplicate_requests(self):
        submissions = PluginSubmissions(self.service)
        preset = mcp_plugins.PRESETS['deepwiki']
        self.fetch.return_value = [{**SEARCH, 'name': 'read_wiki_structure'}]
        body = PluginSubmission(endpoint=preset['endpoint'], name=preset['name'], description=preset['description'])
        plugin_id = (await submissions.submit(2, body))['id']
        self.assertEqual({'deepwiki': 'pending'}, await self.service.preset_reviews(2))
        with self.assertRaises(HTTPException):
            await submissions.submit(2, body)
        inspected = await submissions.inspect(1, plugin_id, PluginReviewProbe())
        await submissions.review(1, plugin_id, PluginReview(decision='approve', fingerprint=inspected['fingerprint'],
                                 tool_names=['read_wiki_structure']))
        self.assertEqual('deepwiki', (await self.service.user_catalog(2))[0]['presetId'])
        with self.assertRaises(HTTPException):
            await submissions.submit(2, body)

    def test_bearer_header_normalizes_pasted_prefix(self):
        self.assertEqual({'Authorization': 'Bearer abc12345'},
                         mcp_plugins.authorization_headers('bearer', token='  bearer abc12345 '))

    async def test_github_publication_waits_for_platform_review(self):
        submissions = PluginSubmissions(self.service)
        await self.database.execute(
            "INSERT INTO agent_plugin_shop_product(plugin_id,name,listed) VALUES('github','GitHub',FALSE)")
        self.assertEqual('pending', await submissions.submit_github())
        self.assertEqual(0, await self.database.fetch_val("SELECT listed FROM agent_plugin_shop_product"))
        with self.assertRaises(HTTPException):
            await submissions.review(2, 'github', PluginReview(decision='approve'))
        await submissions.review(1, 'github', PluginReview(decision='approve'))
        self.assertEqual('approved', await submissions.submit_github())
        self.assertEqual(1, await self.database.fetch_val("SELECT listed FROM agent_plugin_shop_product"))

    async def test_unreviewed_legacy_connector_cannot_use_its_previous_activation(self):
        await self.database.execute('''INSERT INTO agent_mcp_plugin(plugin_id,owner_id,name,description,endpoint,tools_json)
            VALUES('legacy',2,'Legacy','Legacy',:endpoint,:tools)''', {'endpoint': URL, 'tools': json.dumps([SEARCH])})
        await self.database.execute("INSERT INTO agent_mcp_plugin_user VALUES('legacy',2)")
        self.assertEqual([], await self.service.user_catalog(2))
        old_grant = [{'plugin_id': 'legacy', 'version': '1'}]
        result = await self.service.execute(call(2, old_grant, plugin_id='legacy'))
        self.assertEqual('tool_error', result['status'])
        self.invoke.assert_not_awaited()

    async def test_standalone_skill_review_shop_entitlement_and_prompt_loading(self):
        submitted = PluginSubmissions(self.service)
        skills = StandaloneSkills(self.database)
        draft = import_markdown('---\nname: 周报\ndescription: 整理工作日志\n---\n按项目列出已完成事项。')
        self.assertEqual('周报', draft.name)
        with self.assertRaises(HTTPException):
            import_markdown('---\nname: [invalid]\n---\n正文')
        private = (await submitted.submit_skill(2, SkillSubmission(skill=draft)))['id']
        public = (await submitted.submit_skill(2, SkillSubmission(skill=draft, marketplace={
            'category': '办公', 'example': '做一份工作周报', 'coinPrice': 3})))['id']
        rejected = (await submitted.submit_skill(2, SkillSubmission(skill=draft)))['id']
        self.assertEqual([], await submitted.mine(2))
        self.assertEqual(3, len(await submitted.mine(2, skills=True)))
        self.assertEqual([], await skills.catalog(2))
        with self.assertRaises(HTTPException) as error:
            await skills.set_enabled(2, private, True)
        self.assertEqual(404, error.exception.status_code)
        with self.assertRaises(HTTPException) as error:
            await submitted.review(3, private, PluginReview(decision='approve'))
        self.assertEqual(403, error.exception.status_code)
        for sid in (private, public):
            await submitted.review(1, sid, PluginReview(decision='approve'))
        await submitted.review(1, rejected, PluginReview(decision='reject', note='请补充实际步骤'))
        self.fetch.assert_not_awaited()
        self.assertEqual(1, await self.database.fetch_val('SELECT COUNT(*) FROM agent_plugin_shop_product'))
        self.assertEqual(3, await self.database.fetch_val('SELECT coin_price FROM agent_plugin_shop_product'))
        self.assertEqual([], await skills.catalog(3))
        self.assertEqual({}, await skills.model_context(2, [private, public]))
        await skills.set_enabled(2, private, True)
        self.assertNotIn(draft.instructions, str(await skills.model_context(2, [])))
        context = await skills.model_context(2, [private, rejected])
        self.assertEqual(draft.instructions, context['loaded_standalone_skills'][0]['instructions'])
        self.assertEqual([private], [item['id'] for item in context['loaded_standalone_skills']])
        await skills.set_enabled(2, private, False)
        self.assertEqual({}, await skills.model_context(2, [private]))
        await self.database.execute('INSERT INTO plugin_shop_order(plugin_id,user_id) VALUES(:id,3)', {'id': public})
        self.assertEqual([public], [item['id'] for item in await skills.catalog(3)])
        await skills.set_enabled(3, public, True)
        self.assertEqual([public], [item['id'] for item in (await skills.model_context(3, [public, private]))['loaded_standalone_skills']])
        self.assertEqual({}, await skills.model_context(2, [public]))

    async def test_marketplace_review_separates_private_plugins_from_public_entitlements(self):
        submissions = PluginSubmissions(self.service)
        source = {'endpoint': URL, 'name': 'Docs', 'description': 'Search documentation'}
        private = (await submissions.submit(2, PluginSubmission.model_validate(source)))['id']
        pixels = BytesIO()
        Image.new('RGB', (32, 32), 'red').save(pixels, 'WEBP')
        icon = ICON_PREFIX + base64.b64encode(pixels.getvalue()).decode('ascii')
        with self.assertRaises(HTTPException) as error:
            await submissions.submit(2, PluginSubmission.model_validate({**source, 'icon': 'data:image/svg+xml;base64,AAAA'}))
        self.assertEqual(422, error.exception.status_code)
        public = (await submissions.submit(2, PluginSubmission.model_validate({**source, 'icon': icon, 'marketplace': {
            'category': 'Developer tools', 'example': 'Find cache documentation', 'coinPrice': 18,
        }})))['id']
        rejected = (await submissions.submit(2, PluginSubmission.model_validate(source)))['id']
        self.fetch.assert_not_awaited()
        self.assertEqual([], await self.service.user_catalog(2))
        self.assertEqual([], await submissions.mine(3))
        self.assertEqual(3, len(await submissions.queue(1, 1)))
        with self.assertRaises(HTTPException) as error:
            await submissions.queue(3, 1)
        self.assertEqual(403, error.exception.status_code)
        with self.assertRaises(ValidationError):
            PluginReview.model_validate({'decision': 'reject'})
        reviewed = await self.service.inspect(1, URL)
        approval = PluginReview.model_validate({'decision': 'approve', 'fingerprint': reviewed['fingerprint'],
                                               'toolNames': ['search-docs']})
        await submissions.review(1, rejected, PluginReview(decision='reject', note='Try again'))
        for plugin_id in (private, public):
            await submissions.review(1, plugin_id, approval)
        with self.assertRaises(HTTPException) as error:
            await submissions.review(1, public, approval)
        self.assertEqual(409, error.exception.status_code)
        self.assertEqual([], await submissions.queue(1, 1))
        self.assertEqual({'approved', 'rejected'}, {item['status'] for item in await submissions.mine(2)})
        offers = self.database.connection.execute('SELECT plugin_id,coin_price,icon FROM agent_plugin_shop_product').fetchall()
        self.assertEqual(1, len(offers))
        self.assertEqual((public, 18), tuple(offers[0])[:2])
        published_icon = offers[0]['icon']
        self.assertTrue(published_icon.startswith(ICON_PREFIX))
        with Image.open(BytesIO(base64.b64decode(published_icon[len(ICON_PREFIX):]))) as image:
            self.assertEqual(('WEBP', (32, 32)), (image.format, image.size))
        self.assertEqual({private, public}, {item['id'] for item in await self.service.user_catalog(2)})
        self.assertEqual([], await self.service.user_catalog(3))
        with self.assertRaises(HTTPException):
            await self.service.set_enabled(3, public, True)
        await self.database.execute('INSERT INTO plugin_shop_order VALUES(:id,3)', {'id': public})
        acquired = await self.service.user_catalog(3)
        self.assertEqual([public], [item['id'] for item in acquired])
        self.assertEqual(published_icon, acquired[0]['icon'])
        self.assertFalse(acquired[0]['enabled'])
        self.assertFalse((await self.service.model_catalog(3, []))['available_plugins'])
        await self.service.set_enabled(3, public, True)
        self.assertEqual([public], [item['plugin_id'] for item in
                                   (await self.service.model_catalog(3, []))['available_plugins']])
        await self.service.unpublish(1, public, 1)
        self.assertEqual([], await self.service.user_catalog(3))
        self.assertEqual(0, await self.database.fetch_val(
            'SELECT listed FROM agent_plugin_shop_product WHERE plugin_id=:id', {'id': public}))
        edited = body(reviewed['tools'], version=2)
        edited.name = 'Updated docs'
        edited.description = 'Search updated documentation'
        await self.service.publish(1, public, edited)
        offer = await self.database.fetch_one(
            'SELECT name,description,listed,coin_price,author_id FROM agent_plugin_shop_product WHERE plugin_id=:id',
            {'id': public})
        self.assertEqual((edited.name, edited.description, 1, 18, 2), tuple(offer))
        self.assertTrue((await self.service.user_catalog(3))[0]['enabled'])
        await self.service.publish(1, private, body(reviewed['tools'], version=1))
        self.assertEqual(1, await self.database.fetch_val('SELECT COUNT(*) FROM agent_plugin_shop_product'))
        with self.assertRaises(HTTPException) as error:
            await self.service.publish(1, 'submitted_unreviewed', body(reviewed['tools']))
        self.assertEqual(409, error.exception.status_code)

    async def test_pending_limit_is_per_submitter_and_review_frees_a_slot(self):
        submissions = PluginSubmissions(self.service)
        proposal = PluginSubmission(name='Docs', description='Search documentation', endpoint=URL)
        pending = [await submissions.submit(2, proposal) for _ in range(5)]
        with self.assertRaises(HTTPException) as error:
            await submissions.submit(2, proposal)
        self.assertEqual(429, error.exception.status_code)
        self.assertEqual('pending', (await submissions.submit(3, proposal))['status'])
        await submissions.review(1, pending[0]['id'], PluginReview(decision='reject', note='Duplicate'))
        self.assertEqual('pending', (await submissions.submit(2, proposal))['status'])
        self.assertEqual(6, len(await submissions.queue(1, 1)))

    async def test_remote_failures_log_only_operation_type_and_status(self):
        request = httpx.Request('POST', URL, headers={'Authorization': 'Bearer private-token'})
        response = httpx.Response(503, request=request, text='private-response')
        failure = httpx.HTTPStatusError('private-exception', request=request, response=response)
        self.fetch.side_effect = failure
        with self.assertLogs(mcp_plugins.log, 'WARNING') as listing:
            with self.assertRaises(HTTPException) as error:
                await self.service.inspect(1, URL)
        self.assertEqual(502, error.exception.status_code)
        self.assertEqual(['WARNING:app.services.mcp_plugins:MCP plugin operation=tools/list '
                          'error=HTTPStatusError http_status=503'], listing.output)

        self.fetch.side_effect = None
        await self.service.publish(1, 'docs', body(self.fetch.return_value))
        await self.service.set_enabled(2, 'docs', True)
        grant = (await self.service.discover(call(2)))['plugin_discovery']
        self.invoke.side_effect = ExceptionGroup('private-group', [failure])
        with self.assertLogs(mcp_plugins.log, 'WARNING') as calling:
            result = await self.service.execute(call(2, [grant]))
        self.assertEqual('tool_error', result['status'])
        self.assertEqual(['WARNING:app.services.mcp_plugins:MCP plugin operation=tools/call '
                          'error=HTTPStatusError http_status=503'], calling.output)

    async def test_live_publish_activation_discovery_call_update_and_unpublish(self):
        self.assertEqual([], await self.service.user_catalog(2))
        inspected = await self.service.inspect(1, URL)
        await self.service.publish(1, 'docs', body(inspected['tools']))
        self.assertFalse((await self.service.user_catalog(2))[0]['enabled'])
        await self.service.set_enabled(2, 'docs', True)
        catalog = await self.service.model_catalog(2, [])
        self.assertEqual([{'plugin_id': 'docs', 'name': 'Docs', 'description': 'Search documentation'}],
                         catalog['available_plugins'])
        self.assertEqual([], catalog['available_plugin_tools'])
        self.assertEqual([], (await self.service.model_catalog(3, []))['available_plugins'])
        loaded = await self.service.discover(call(2))
        grant = loaded['plugin_discovery']
        expanded = await self.service.model_catalog(2, [grant])
        self.assertEqual(['search-docs'], [tool['tool_name'] for tool in expanded['available_plugin_tools'][0]['tools']])
        for denied in (call(3, [grant]), call(2), call(2, [grant], tool='unapproved')):
            self.assertEqual('tool_error', (await self.service.execute(denied))['status'])
        self.invoke.assert_not_awaited()
        result = await self.service.execute(call(2, [grant]))
        self.assertEqual('succeeded', result['status'])
        self.invoke.assert_awaited_once_with(URL, 'search-docs', {'query': 'cache'})
        self.fetch.return_value = [{**SEARCH, 'description': 'Updated definition'}]
        await self.service.publish(1, 'docs', body(self.fetch.return_value, version=1))
        self.assertEqual('tool_error', (await self.service.execute(call(2, [grant])))['status'])
        self.assertEqual([], (await self.service.model_catalog(2, [grant]))['available_plugin_tools'])
        new = (await self.service.discover(call(2)))['plugin_discovery']
        self.assertEqual('2', new['version'])
        await self.service.unpublish(1, 'docs', 2)
        self.assertEqual([], await self.service.user_catalog(2))
        self.assertEqual('tool_error', (await self.service.execute(call(2, [new])))['status'])
        self.invoke.assert_awaited_once()

    async def test_publish_rechecks_snapshot_and_endpoint_changes_require_reactivation(self):
        with self.assertRaises(HTTPException) as error:
            await self.service.publish(1, 'docs', body([SEARCH]))
        self.assertEqual(409, error.exception.status_code)
        self.assertEqual([], await self.service.user_catalog(2))
        await self.service.publish(1, 'docs', body(self.fetch.return_value))
        await self.service.set_enabled(2, 'docs', True)
        await self.service.publish(1, 'docs', body(self.fetch.return_value, version=1,
                                                  endpoint='https://new.example.org/mcp'))
        self.assertFalse((await self.service.user_catalog(2))[0]['enabled'])
        with self.assertRaises(HTTPException):
            await self.service.publish(1, 'docs', body(self.fetch.return_value, version=1))

    async def test_skill_instructions_load_only_for_the_discovered_version(self):
        guide = SimpleNamespace(name='Research docs', description='Prepare a documented explanation',
                                instructions='Find sources and group results by topic.')
        other_guide = SimpleNamespace(name='Release notes', description='Summarize releases',
                                      instructions='Sort the releases chronologically.')
        await self.service.publish(1, 'docs', body(self.fetch.return_value, skill=guide))
        await self.service.publish(1, 'releases', body(self.fetch.return_value, skill=other_guide))
        for plugin_id in ('docs', 'releases'):
            await self.service.set_enabled(2, plugin_id, True)

        user_catalog = await self.service.user_catalog(2)
        self.assertEqual({'name': guide.name, 'description': guide.description}, user_catalog[0]['skill'])
        self.assertEqual(vars(guide), (await self.service.admin_list(1))[0]['skill'])
        catalog = await self.service.model_catalog(2, [])
        self.assertEqual(user_catalog[0]['skill'], catalog['available_plugins'][0]['skill'])
        self.assertFalse(catalog['available_plugin_tools'])

        grant = (await self.service.discover(call(2)))['plugin_discovery']
        catalog = await self.service.model_catalog(2, [grant])
        self.assertEqual(vars(guide), catalog['available_plugin_tools'][0]['skill'])
        self.assertEqual('releases', catalog['available_plugins'][0]['plugin_id'])
        self.assertNotIn(other_guide.instructions, json.dumps(catalog))
        self.assertFalse((await self.service.model_catalog(3, [grant]))['available_plugin_tools'])

        await self.service.publish(1, 'docs', body(self.fetch.return_value, version=1, skill=other_guide))
        catalog = await self.service.model_catalog(2, [grant])
        self.assertFalse(catalog['available_plugin_tools'])
        self.assertNotIn(other_guide.instructions, json.dumps(catalog))
        new_grant = (await self.service.discover(call(2)))['plugin_discovery']
        expanded = (await self.service.model_catalog(2, [new_grant]))['available_plugin_tools']
        self.assertEqual(vars(other_guide), expanded[0]['skill'])
        await self.service.set_enabled(2, 'docs', False)
        self.assertFalse((await self.service.model_catalog(2, [new_grant]))['available_plugin_tools'])

    async def test_public_destination_filter_rejects_mixed_dns_answers(self):
        replies = [(socket.AF_INET, socket.SOCK_STREAM, 6, '', (address, 443))
                   for address in ('8.8.8.8', '10.0.0.2')]
        with patch('asyncio.get_running_loop', return_value=SimpleNamespace(getaddrinfo=AsyncMock(return_value=replies))):
            with self.assertRaises(ValueError):
                await mcp_plugins.public_address('tools.example.org')
        transport = mcp_plugins.PinnedTransport(httpx.URL(URL), '8.8.8.8')
        upstream = AsyncMock(return_value=httpx.Response(200))
        try:
            with patch.object(httpx.AsyncHTTPTransport, 'handle_async_request', upstream):
                await transport.handle_async_request(httpx.Request('POST', URL))
            request = upstream.await_args.args[0]
            self.assertEqual('8.8.8.8', request.url.host)
            self.assertEqual('tools.example.org', request.headers['host'])
            self.assertEqual('tools.example.org', request.extensions['sni_hostname'])
        finally:
            await transport.aclose()

    async def test_streamable_http_lists_paged_metadata_and_calls_selected_tool(self):
        requests = []

        async def server(request):
            self.assertEqual('Bearer test-credential', request.headers.get('authorization'))
            payload = json.loads(request.content)
            method = payload['method']
            requests.append(method)
            if method == 'initialize':
                response = {'protocolVersion': payload['params']['protocolVersion'], 'capabilities': {'tools': {}},
                            'serverInfo': {'name': 'fixture', 'version': '1'}}
            elif method == 'notifications/initialized':
                return httpx.Response(202)
            elif method == 'tools/list':
                tool = {'name': 'search-docs' if not payload.get('params', {}).get('cursor') else 'second',
                        'inputSchema': SEARCH['schema'], 'annotations': {'readOnlyHint': True}}
                response = {'tools': [tool]}
                if tool['name'] == 'search-docs':
                    response['nextCursor'] = 'page-2'
            else:
                self.assertEqual('tools/call', method)
                self.assertEqual({'name': 'search-docs', 'arguments': {'query': 'cache'}}, payload['params'])
                response = {'content': [{'type': 'text', 'text': 'Cache documentation'}]}
            return httpx.Response(200, json={'jsonrpc': '2.0', 'id': payload['id'], 'result': response})

        with patch.object(mcp_plugins, 'public_address', AsyncMock(return_value='8.8.8.8')), \
             patch.object(mcp_plugins, 'PinnedTransport', lambda *_: httpx.MockTransport(server)):
            headers = {'Authorization': 'Bearer test-credential'}
            tools = await mcp_plugins.fetch_tools(URL, headers=headers)
            self.assertEqual(['search-docs', 'second'], [tool['name'] for tool in tools])
            self.assertEqual('Cache documentation', await mcp_plugins.invoke_tool(
                URL, 'search-docs', {'query': 'cache'}, headers=headers))
        self.assertEqual(['initialize', 'notifications/initialized', 'tools/list', 'tools/list',
                          'initialize', 'notifications/initialized', 'tools/call'], requests)

    def test_tools_with_writes_or_unsupported_schemas_cannot_be_published(self):
        for endpoint in ('https://127.0.0.1/mcp', 'https://[::1]/mcp', 'https://tools.test:8443/mcp',
                         'http://tools.test/mcp', 'https://secret@tools.test/mcp', 'https://tools.test/mcp?token=x'):
            with self.assertRaises(ValueError):
                mcp_plugins.endpoint_url(endpoint)
        schema = SEARCH['schema']
        base = types.Tool(name='search-docs', inputSchema=schema, annotations=types.ToolAnnotations(readOnlyHint=True))
        self.assertTrue(mcp_plugins.discovered_tool(base)['eligible'])
        self.assertFalse(mcp_plugins.discovered_tool(base.model_copy(update={'annotations': None}))['eligible'])
        self.assertFalse(mcp_plugins.discovered_tool(base.model_copy(update={'inputSchema': {
            **schema, 'properties': {'query': {'$ref': 'https://elsewhere.example/schema'}}}}))['eligible'])
