"""Favorites use a per-user selector cache, never cached authorization or article text."""
import asyncio
from contextlib import AsyncExitStack
import json
import os
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.config import settings
from app.graph import action_runtime, main_agent, native_main_agent
from app.graph.state_factory import create_initial_state
from app.rpc import blog_client
from app.security.delegation import current_identity
from app.services import favorite_events as events
from app.services.run_history import public_result, readable_result
from app.services.tool_cache import tool_cache
from app.tools.agent_tool import ToolContext
from app.tools.get_my_favorites import get_my_favorites
from test_tool_cache import RedisStub

NAME = 'get_my_favorites'


class Backend(RedisStub):
    async def get(self, key):
        return self.data.get(key)

    async def eval(self, script, count, key, *args):
        if script == events._ADVANCE:
            if int(self.data.get(key, 0)) >= int(args[0]):
                return 0
            self.data[key] = args[0]
            return 1
        return await super().eval(script, count, key, *args)


def reply(revision=1, ids=None, title='私有资料', accepted=False):
    return {'ids': [42] if ids is None else ids, 'revision': revision, 'accepted': accepted,
            'items': [{'title': title}] if title else []}


class FavoriteTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.redis = Backend()
        self.enterContext(patch.object(tool_cache, 'redis', self.redis))
        self.enterContext(patch.multiple(settings, TOOL_CACHE_ENABLED=True, PRIVATE_TOOLS_ENABLED=True,
                                         FAVORITES_ENABLED=True))
        self.rpc = self.enterContext(patch.object(blog_client, 'list_favorites', AsyncMock(return_value=reply())))
        self.addCleanup(current_identity.reset, current_identity.set({'user_id': 7, 'sid': 'a'*64, 'version': 1}))
        self.context = ToolContext(7, 8, 'run', cache_allowed=True)
        self.state = create_initial_state(7, '查我的收藏', []) | {'conversation_id': 8}

    async def read(self, context=None, page=1):
        return (await get_my_favorites.handler(context or self.context, page=page)).data

    async def test_missing_consumer_dependency_fails_startup_only_when_enabled(self):
        with patch.dict('sys.modules', {'aio_pika': None}), patch.object(settings, 'RABBITMQ_HOST', 'rabbitmq'):
            async with AsyncExitStack() as cleanup:
                with self.assertRaises(ImportError):
                    events.start_consumer(cleanup)
                with patch.object(settings, 'FAVORITES_ENABLED', False):
                    events.start_consumer(cleanup)

    async def test_both_main_interfaces_and_private_result(self):
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import SimpleSpanProcessor
        from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
        from app.services import tracing
        provider = TracerProvider()
        exporter = InMemorySpanExporter()
        provider.add_span_processor(SimpleSpanProcessor(exporter))
        self.addCleanup(provider.shutdown)
        self.enterContext(patch.object(tracing, '_provider', provider))
        native_main_agent.prepare_task(self.state, NAME, {}, 'favorites')
        choice = main_agent.MainDecision(action='call_tool', tool_call={'name': NAME, 'args': {}, 'task_id': 'fav'})
        state = self.state | main_agent.validate_action(self.state, choice, 1)
        result = await action_runtime.execute_tool_node(state | {'main_round': 1, 'main_action': 'call_tool'})
        row = result['task_results']['fav']
        self.assertTrue(row['private_context'])
        self.assertFalse(public_result(row) or readable_result(row))
        self.assertIn('私有资料', row['result'])
        self.assertNotIn('私有资料', str(self.redis.data))
        self.assertNotIn('私有资料', str(result['observations']))
        with patch.object(settings, 'FAVORITES_ENABLED', False):
            self.assertNotIn(NAME, json.dumps(main_agent.decision_schema(self.state).model_json_schema()))
            with self.assertRaises(PermissionError):
                await action_runtime.execute_tool_node(state)
        self.rpc.assert_awaited_once_with(7, 1, 10, None)
        spans = exporter.get_finished_spans()
        executions = [span.attributes for span in spans if span.name == 'agent.tool.execute']
        self.assertEqual(['granted', 'denied'], [a['tool.permission'] for a in executions])
        self.assertGreater(executions[0]['tool.result_tokens'], 0)
        self.assertIn('agent.favorites.read', {span.name for span in spans})
        self.assertNotIn('私有资料', str([dict(span.attributes) for span in spans]))

    async def test_hint_requires_live_blog_permission_and_fresh_metadata(self):
        await self.read()
        self.rpc.return_value = reply(title='', accepted=True)
        self.assertEqual([], (await self.read())['items'])
        self.rpc.assert_awaited_with(7, 1, 10, {'ids': [42], 'revision': 1})
        self.rpc.side_effect = blog_client.ServiceError(403)
        with self.assertRaises(blog_client.ServiceError):
            await self.read()

    async def test_all_pages_invalidated_for_one_user_only(self):
        other = ToolContext(9, None, '', cache_allowed=True)
        await self.read()
        await self.read(page=2)
        await self.read(other)
        self.assertTrue(await events.advance(self.redis, 7, 4, 'favorites_changed'))
        for value in (4, 3):
            self.assertFalse(await events.advance(self.redis, 7, value, 'favorites_changed'))
        await self.read()
        self.rpc.assert_awaited_with(7, 1, 10, None)
        await self.read(page=2)
        self.rpc.assert_awaited_with(7, 2, 10, None)
        await self.read(other)
        self.assertIsNotNone(self.rpc.await_args.args[-1])

    async def test_delayed_event_refreshes_generation_and_redis_failure_bypasses_cache(self):
        await self.read()
        self.rpc.return_value = reply(2, [], '')
        self.assertEqual([], (await self.read())['items'])
        self.assertEqual('2', await self.redis.get(events.revision_key(7)))
        with patch.object(self.redis, 'get', AsyncMock(side_effect=RedisError())):
            await self.read()
            self.rpc.assert_awaited_with(7, 1, 10, None)

    async def test_inflight_fill_cannot_replace_new_generation(self):
        started, resume = asyncio.Event(), asyncio.Event()

        async def delayed(*args):
            started.set()
            await resume.wait()
            return reply()

        self.rpc.side_effect = delayed
        old = asyncio.create_task(self.read())
        await asyncio.wait_for(started.wait(), 2)
        await events.advance(self.redis, 7, 2, 'favorites_changed')
        self.rpc.side_effect = None
        self.rpc.return_value = reply(2, [], '')
        await self.read()
        resume.set()
        await old
        await self.read()
        self.rpc.assert_awaited_with(7, 1, 10, {'revision': 2, 'ids': []})

    async def test_no_ack_before_redis_commit(self):
        msg = SimpleNamespace(body=b'{"userId":7,"revision":2}', ack=AsyncMock(), reject=AsyncMock())
        with patch.object(self.redis, 'eval', AsyncMock(side_effect=RedisError())):
            with self.assertRaises(RedisError):
                await events.consume(msg, self.redis)
        msg.ack.assert_not_awaited()
        await events.consume(msg, self.redis)
        msg.ack.assert_awaited_once()
        msg.body = b'{"userId":true,"revision":1}'
        await events.consume(msg, self.redis)
        msg.reject.assert_awaited_once_with(requeue=False)


@unittest.skipUnless(os.getenv('EASYJOB_FAVORITE_MQ_TEST') == '1', 'requires disposable RabbitMQ and Redis')
class DeliveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_broker_to_redis_and_out_of_order_delivery(self):
        import aio_pika
        port = int(os.getenv('EASYJOB_TEST_AMQP_PORT', '5672'))
        redis = Redis(host='127.0.0.1', port=int(os.getenv('EASYJOB_TEST_REDIS_PORT', '6379')), decode_responses=True)
        self.addAsyncCleanup(redis.aclose, close_connection_pool=True)
        queue = 'test.favorites.' + uuid4().hex
        uid = uuid4().int % (2**62) + 1
        key = events.revision_key(uid)

        async def clear_revision():
            await redis.delete(key)

        self.addAsyncCleanup(clear_revision)
        self.enterContext(patch.object(events, 'QUEUE', queue))
        self.enterContext(patch.object(tool_cache, 'redis', redis))
        self.enterContext(patch.multiple(settings, RABBITMQ_HOST='127.0.0.1', RABBITMQ_PORT=port,
                                         RABBITMQ_USERNAME='guest', RABBITMQ_PASSWORD='guest', RABBITMQ_VHOST='/',
                                         PRIVATE_TOOLS_ENABLED=True, FAVORITES_ENABLED=True, TOOL_CACHE_ENABLED=True))
        async with await aio_pika.connect(host='127.0.0.1', port=port) as broker:
            channel = await broker.channel()
            test_queue = await channel.declare_queue(queue, durable=True)
            try:
                async with AsyncExitStack() as stack:
                    events.start_consumer(stack)
                    latest = 2**53 + 1
                    for revision in (latest, latest - 1, latest):
                        body = json.dumps({'userId': uid, 'revision': revision}).encode()
                        await channel.default_exchange.publish(aio_pika.Message(body), routing_key=queue)
                    async with asyncio.timeout(10):
                        while await redis.get(key) != str(latest):
                            await asyncio.sleep(0.05)
                    self.assertFalse(await events.advance(redis, uid, latest - 1, 'favorites_changed'))
                    self.assertTrue(300 < await redis.ttl(key) <= 900)
            finally:
                await test_queue.delete(if_unused=False, if_empty=False)
