"""Offline policy/adapter tests plus the same operations against CI's disposable Redis."""
import asyncio
from datetime import datetime, timedelta
import os
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.config import settings
from app.graph import action_runtime
from app.graph.nodes import search_worker
from app.services import page_reader
from app.services import tool_cache as cache
from app.services.public_sources import source_entry
from app.services.query_rewrite import ResolvedFilters
from app.services.run_history import instant
from app.services.tool_cache import CachePolicy, ToolCache, tool_cache
from app.tools.public_queries import PUBLIC_QUERIES, PublicQuery, public_catalog
from test_main_tools import planned, decision

STATE = {'run_id': 'r1', 'user_id': 7, 'conversation_id': 11}
PAGE = {'title': 'example', 'content': 'public body', 'contentScope': 'page_content', 'contentTruncated': False}


class RedisStub:
    """Model the atomic Redis operations. The integration job runs the actual Lua scripts."""
    def __init__(self):
        self.data = {}
        self.expires = {}
        self.calls = 0

    async def delete(self, *keys):
        return sum(self.data.pop(key, None) is not None for key in keys)

    async def eval(self, script, count, key, *args):
        self.calls += 1
        if script == cache._CLAIM:
            lock, owner, mode = args
            if mode == 'wait' and lock in self.data:
                return 0
            if self.expires.get(key, float('inf')) <= cache.time():
                self.data.pop(key, None)
                self.expires.pop(key, None)
            if key in self.data and mode != 'refresh':
                return self.data[key]
            if lock in self.data:
                return [self.data.get(key, '')] if mode == 'refresh' else 0
            self.data[lock] = owner
            return 1
        if script == cache._REMOVE_BAD:
            return await self.delete(key) if self.data.get(key) == args[0] else 0
        if script != cache._FINISH:
            raise AssertionError('unknown command')
        lock, owner, payload, ttl = args
        if self.data.get(lock) != owner:
            return 0
        if payload:
            self.data[key] = payload
            self.expires[key] = cache.time() + ttl
        return await self.delete(lock)


class ToolCacheTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.redis = RedisStub()
        self.enterContext(patch.object(tool_cache, 'redis', self.redis))
        self.enterContext(patch.object(settings, 'TOOL_CACHE_ENABLED', True))
        self.enterContext(patch.object(settings, 'AGENT_WEB_SEARCH_ENABLED', True))
        self.enterContext(patch.object(settings, 'DEEPSEEK_API_KEY', 'offline'))
        self.policy = CachePolicy('session', 60)
        self.load = AsyncMock(return_value='value')

    async def read(self, state=STATE, policy=None):
        return await tool_cache.read(state, 'lookup', {}, policy or self.policy, self.load, bool)

    async def test_scope_boundaries_and_missing_identity(self):
        for scope, expected in [('global', 1), ('user', 2), ('session', 3), ('run', 4)]:
            with self.subTest(scope=scope):
                self.load.reset_mock()
                for state in (STATE, STATE | {'run_id': 'r2'}, STATE | {'run_id': 'r3', 'conversation_id': 12},
                              STATE | {'user_id': 8}):
                    await self.read(state, CachePolicy(scope, 30))
                self.assertEqual(expected, self.load.await_count)
        for extra in ({'user_id': None}, {'conversation_id': None}, {'private_context': True},
                      {'run_only_web': True}, {'browser_session_id': 'link'}):
            self.assertIsNone((await self.read(STATE | extra))[1])
        self.assertIsNone((await self.read(STATE | {'run_id': ''}, CachePolicy('run', 1)))[1])

    def test_keys_are_canonical_and_policies_are_checked_at_registration(self):
        args = {'a': 2, 'q': 'secret-argument'}
        key = self.policy.key(STATE, 'lookup', args)
        self.assertNotIn('secret-argument', key)
        self.assertEqual(key, self.policy.key(STATE, 'lookup', {'q': 'secret-argument', 'a': 2}))
        self.assertNotEqual(key, self.policy.key(STATE, 'other', args))
        self.assertNotEqual(key, self.policy.key(STATE, 'lookup', args | {'a': 3}))
        self.assertNotEqual(key, CachePolicy('session', 60, version=2).key(STATE, 'lookup', args))
        for scope, ttl in [('other', 30), ('global', True), ('session', 0), ('run', 86401)]:
            with self.assertRaises(ValueError):
                CachePolicy(scope, ttl)
        tool = PUBLIC_QUERIES['get_trending_topics'].tool
        with self.assertRaisesRegex(ValueError, 'Invalid cache policy'):
            public_catalog(PublicQuery(tool, 'external', 'web_search', cache=self.policy))

    async def test_ttl_is_absolute_refresh_invalidation_and_disable(self):
        with patch.object(cache, 'time', return_value=100):
            _, miss = await self.read()
        self.assertEqual('miss', miss['status'])
        with patch.object(cache, 'time', return_value=159):
            _, hit = await self.read()
        self.assertEqual(59, hit['age_seconds'])
        self.assertEqual(miss['observed_at'], hit['observed_at'])
        self.load.assert_awaited_once()
        self.load.return_value = 'updated'
        with patch.object(cache, 'time', return_value=161):
            self.assertEqual('updated', (await self.read())[0])
        await self.read()
        self.load.return_value = 'fresh'
        self.assertEqual('fresh', (await self.read(STATE | {'request_goal': '重新查询'}))[0])
        self.assertEqual('fresh', (await self.read())[0])
        self.assertEqual(1, await tool_cache.invalidate(STATE, 'lookup', {}, self.policy))
        with patch.object(settings, 'TOOL_CACHE_ENABLED', False):
            self.assertEqual(('fresh', None), await self.read())
        self.assertFalse(self.redis.data)

    async def test_other_clock_and_latest_do_not_clear_shared_cache(self):
        policy = CachePolicy('global', 60)
        with patch.object(cache, 'time', return_value=100.05):
            await self.read(policy=policy)
        with patch.object(cache, 'time', return_value=100):
            for request in ('最新热门话题', 'latest topics'):
                value, meta = await self.read(STATE | {'user_id': 8, 'request_goal': request}, policy)
                self.assertEqual(('value', 'hit', 0), (value, meta['status'], meta['age_seconds']))
        self.load.assert_awaited_once()

    async def test_failed_refresh_keeps_snapshot_and_does_not_extend_expiry(self):
        await check_refresh(self, self.redis)
        with patch.object(cache, 'time', return_value=100):
            await self.read()
        with patch.object(cache, 'time', return_value=159):
            self.load.side_effect = TimeoutError
            with self.assertRaises(TimeoutError):
                await self.read(STATE | {'request_goal': '实时查询'})
            self.assertEqual('value', (await self.read())[0])
        with patch.object(cache, 'time', return_value=160):
            self.load.side_effect = None
            self.load.return_value = 'replacement'
            self.assertEqual('replacement', (await self.read())[0])

    async def test_failures_do_not_poison_other_requests_or_repeat_the_loader(self):
        self.load.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            await self.read()
        self.assertFalse(self.redis.data)
        self.load.side_effect = None
        with patch.object(self.redis, 'eval', AsyncMock(side_effect=RedisError())):
            self.assertEqual(('value', None), await self.read())
        self.assertEqual(2, self.load.await_count)
        self.redis.data[self.policy.key(STATE, 'lookup', {})] = 'bad json'
        self.assertEqual(('value', None), await self.read())
        for value in ('', 'x' * 300000):
            self.load.return_value = value
            self.assertEqual((value, None), await self.read())
            self.assertFalse(self.redis.data)

    async def test_cancellation_releases_lease_and_invalidation_fences_pending_write(self):
        await check_lease(self, self.redis)

    async def test_identical_concurrent_reads_are_merged(self):
        await check_concurrency(self, self.redis)

    async def test_trending_checks_policy_and_result_budget_even_on_hit(self):
        async def execute(tid, **overrides):
            state = planned(decision('get_trending_topics', {}, tid=tid))
            return (await action_runtime.execute_tool_node(state | overrides))['task_results'][tid]

        rows = [{'tag_name': 'example', 'use_count': 7}]
        with patch('app.tools.get_trending_topics.public_read', AsyncMock(return_value=rows)) as rpc:
            first = await execute('first')
            second = await execute('second', user_id=8)
            self.assertEqual('hit', second['tool_cache']['status'])
            self.assertEqual('second', second['task_id'])
            self.assertEqual(first['source_run_updated_at'], second['source_run_updated_at'])
            rpc.assert_awaited_once()
            calls = self.redis.calls
            with self.assertRaises(PermissionError):
                await execute('blocked', restricted_capabilities=['platform_read'])
            self.assertEqual(calls, self.redis.calls)
            with patch.object(settings, 'TASK_RESULT_MAX_CHARS', 5):
                rejected = await execute('small')
                self.assertEqual('QUERY_RESULT_TOO_LARGE', rejected['tool_failure']['code'])
            self.assertFalse(self.redis.data)

    async def test_search_rebuilds_citations_and_preserves_original_age(self):
        async def execute(tid, cid):
            state = planned(decision('web_search', {'query': 'Agent'}, tid=tid))
            update = await action_runtime.execute_tool_node(state | {'conversation_id': cid})
            return update['task_results'][tid]

        rows = [PAGE | {'url': 'https://example.org/doc'}]
        with (patch.object(search_worker.filter_resolver_instance, 'resolve', AsyncMock(return_value=ResolvedFilters())),
              patch.object(search_worker, 'do_search', AsyncMock(return_value=rows)) as web):
            first = await execute('first', 11)
            second = await execute('second', 11)
            web.assert_awaited_once()
            self.assertEqual(['second:web1'], list(second['citation_contents']))
            self.assertNotIn('first:web1', second['result'])
            observed = instant(first['source_run_updated_at'])
            saved = source_entry('second', second, datetime.now() + timedelta(hours=1))
            self.assertEqual(observed, saved['observed_at'])
            self.assertEqual(observed + timedelta(days=1), saved['expires_at'])
            await execute('other', 12)
            self.assertEqual(2, web.await_count)

    async def test_page_hit_requires_live_web_permission_and_an_allowed_url(self):
        url = 'https://example.org/doc'

        async def execute(tid, goal):
            state = planned(decision('read_webpage', {'urls': [url]}, tid=tid))
            update = await action_runtime.execute_tool_node(state | {'conversation_id': 42, 'user_message': goal})
            return update['task_results'][tid]

        with patch.object(page_reader, 'do_fetch', AsyncMock(return_value=PAGE)) as fetch:
            await execute('first', url)
            self.assertEqual('hit', (await execute('second', url))['tool_cache']['status'])
            with self.assertRaises(PermissionError):
                await execute('invalid', 'unrelated')
            with patch.object(settings, 'AGENT_WEB_SEARCH_ENABLED', False), self.assertRaises(PermissionError):
                await execute('disabled', url)
            fetch.assert_awaited_once()


async def check_refresh(case, redis):
    policy = CachePolicy('global', 60)
    name = 'test_' + uuid4().hex
    client = ToolCache(redis)
    started, finish = asyncio.Event(), asyncio.Event()

    async def slow_failure():
        started.set()
        await finish.wait()
        raise TimeoutError()

    async def read(fn, message=''):
        return await client.read(STATE | {'request_goal': message}, name, {}, policy, fn, bool)

    try:
        _, initial = await read(AsyncMock(return_value='old'))
        leader = asyncio.create_task(read(slow_failure, '刷新'))
        await asyncio.wait_for(started.wait(), 2)
        follower = asyncio.create_task(read(AsyncMock(return_value='new'), '重新查询'))
        await asyncio.sleep(0.01)
        hit = await read(AsyncMock(side_effect=AssertionError('deleted old data')))
        case.assertEqual(('old', initial['observed_at']), (hit[0], hit[1]['observed_at']))
        finish.set()
        with case.assertRaises(TimeoutError):
            await leader
        case.assertEqual('new', (await follower)[0])
        with case.assertRaises(TimeoutError):
            await read(AsyncMock(side_effect=TimeoutError), '刷新')
        case.assertEqual('new', (await read(AsyncMock(return_value='miss')))[0])
    finally:
        finish.set()
        await client.invalidate(STATE, name, {}, policy)


async def check_concurrency(case, redis):
    calls = 0
    async def load():
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.09)
        return 'one'

    policy = CachePolicy('global', 60)
    name = 'test_' + uuid4().hex
    clients = [ToolCache(redis), ToolCache(redis)]
    try:
        results = await asyncio.gather(*(clients[i % 2].read(STATE | {'user_id': i + 1}, name, {}, policy, load, bool)
                                         for i in range(100)))
        case.assertEqual(1, calls)
        case.assertEqual({'one'}, {value for value, _ in results})
        case.assertEqual(1, sum(meta['status'] == 'miss' for _, meta in results))
    finally:
        await clients[0].invalidate(STATE, name, {}, policy)


async def check_lease(case, redis):
    name = 'test_' + uuid4().hex
    client = ToolCache(redis)
    policy = CachePolicy('user', 30)
    started, finish = asyncio.Event(), asyncio.Event()

    async def slow():
        started.set()
        await finish.wait()
        return 'old'

    async def read(load):
        return await client.read(STATE, name, {}, policy, load, bool)

    try:
        task = asyncio.create_task(read(slow))
        await asyncio.wait_for(started.wait(), 2)
        task.cancel()
        with case.assertRaises(asyncio.CancelledError):
            await task
        started.clear()
        old = asyncio.create_task(read(slow))
        await asyncio.wait_for(started.wait(), 2)
        await client.invalidate(STATE, name, {}, policy)
        await read(AsyncMock(return_value='new'))
        finish.set()
        await old
        value, meta = await read(AsyncMock(side_effect=AssertionError('unexpected miss')))
        case.assertEqual(('new', 'hit'), (value, meta['status']))
    finally:
        finish.set()
        await client.invalidate(STATE, name, {}, policy)


@unittest.skipUnless(os.getenv('EASYJOB_TOOL_CACHE_REDIS_TEST') == '1', 'requires isolated Redis')
class RedisToolCacheTests(unittest.IsolatedAsyncioTestCase):
    async def test_redis_scripts(self):
        client = Redis(host='127.0.0.1', port=int(os.getenv('EASYJOB_TEST_REDIS_PORT', '6379')), decode_responses=True)
        self.addAsyncCleanup(client.aclose, close_connection_pool=True)
        with patch.object(settings, 'TOOL_CACHE_ENABLED', True):
            await check_concurrency(self, client)
            await check_lease(self, client)
            await check_refresh(self, client)
            name = 'test_' + uuid4().hex
            policy = CachePolicy('session', 60)
            key = policy.key(STATE, name, {})
            backend = ToolCache(client)
            self.addAsyncCleanup(backend.invalidate, STATE, name, {}, policy)
            load = AsyncMock(return_value='text')
            await backend.read(STATE, name, {}, policy, load, bool)
            self.assertTrue(0 < await client.ttl(key) <= policy.ttl)
            await client.set(key, 'invalid-json', ex=60)
            self.assertEqual(('text', None), await backend.read(STATE, name, {}, policy, load, bool))
            self.assertIsNone(await client.get(key))
