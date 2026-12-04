import json
import socket
import sqlite3
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

import httpx
from fastapi import HTTPException
from mcp import types

from app.services import mcp_plugins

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
        self.connection.executescript("""
            CREATE TABLE user_info(user_id INTEGER PRIMARY KEY, role INTEGER, status INTEGER);
            INSERT INTO user_info VALUES (1,2,1),(2,1,1),(3,1,1),(4,2,0);
            CREATE TABLE agent_mcp_plugin(plugin_id TEXT PRIMARY KEY,name TEXT,description TEXT,endpoint TEXT,
                tools_json TEXT,updated_by INTEGER,version INTEGER DEFAULT 1,published BOOLEAN DEFAULT 1,
                skill_name TEXT,skill_description TEXT,skill_instructions TEXT);
            CREATE TABLE agent_mcp_plugin_user(plugin_id TEXT,user_id INTEGER,PRIMARY KEY(plugin_id,user_id));
        """)

    def query(self, sql, values):
        sql = sql.removesuffix(' FOR UPDATE').replace('INSERT IGNORE', 'INSERT OR IGNORE')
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
                           tool_names=['search-docs'], skill=skill)


def call(uid, grants=None, *, plugin_id='docs', tool='search-docs'):
    return {'user_id': uid, 'plugin_discoveries': grants or [],
            'current_task': {'tool_args': {'plugin_id': plugin_id, 'tool_name': tool, 'arguments_json': '{"query":"cache"}'}}}


class McpPluginDirectoryTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.database = CatalogDatabase()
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

    async def test_live_publish_activation_discovery_call_update_and_unpublish(self):
        self.assertEqual([], await self.service.user_catalog(2))
        inspected = await self.service.inspect(1, URL)
        await self.service.publish(1, 'docs', body(inspected['tools']))
        self.assertFalse((await self.service.user_catalog(2))[0]['enabled'])
        await self.service.set_enabled(2, 'docs', True)
        catalog = await self.service.model_catalog(2, [])
        self.assertEqual([{'plugin_id': 'docs', 'description': 'Search documentation'}], catalog['available_plugins'])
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
            tools = await mcp_plugins.fetch_tools(URL)
            self.assertEqual(['search-docs', 'second'], [tool['name'] for tool in tools])
            self.assertEqual('Cache documentation', await mcp_plugins.invoke_tool(URL, 'search-docs', {'query': 'cache'}))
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
