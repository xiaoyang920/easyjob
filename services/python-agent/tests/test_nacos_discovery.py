import asyncio
import logging
import os
import unittest
from types import SimpleNamespace
from uuid import uuid4
from unittest.mock import AsyncMock, patch

from v2.nacos import DeregisterInstanceParam, Instance, ListInstanceParam, NacosException, NacosNamingService, RegisterInstanceParam
from v2.nacos.naming.model.naming_request import ServiceQueryRequest
from v2.nacos.naming.model.service import Service

from app.rpc.discovery import Catalog
from app.rpc.nacos_discovery import NacosPeerDiscovery, naming_config


class NacosPeerDiscoveryTests(unittest.IsolatedAsyncioTestCase):
    @unittest.skipUnless(os.getenv('EASYJOB_NACOS_LIVE_TEST') == '1', 'requires a disposable Nacos server')
    async def test_real_empty_push_withdraws_the_last_peer(self):
        group = f'test-{uuid4()}'
        publisher = await NacosNamingService.create_naming_service(naming_config())
        blog = RegisterInstanceParam(service_name='easyjob-blog', group_name=group, ip='127.0.0.1', port=18080,
                                     metadata={'rpc_port': '20881'})
        with patch.dict(os.environ, {'EASYJOB_NACOS_GROUP': group}), patch('app.rpc.blog_client.pool.reconcile', new_callable=AsyncMock):
            discovery = NacosPeerDiscovery(self.catalog)
            try:
                await publisher.register_instance(blog)
                await discovery.start()
                self.assertEqual(self.catalog.healthy_targets(), ('127.0.0.1:20881',))
                await publisher.deregister_instance(DeregisterInstanceParam(**blog.model_dump()))
                async with asyncio.timeout(4):
                    while self.catalog.healthy_targets():
                        await asyncio.sleep(0.05)
            finally:
                await discovery.close()
                await publisher.shutdown()

    @unittest.skipUnless(os.getenv('EASYJOB_NACOS_LIVE_TEST') == '1', 'requires a disposable Nacos server')
    async def test_live_subscribed_cache_cannot_extend_expiry_when_network_query_fails(self):
        group = f'test-{uuid4()}'
        publisher = await NacosNamingService.create_naming_service(naming_config())
        blog = RegisterInstanceParam(service_name='easyjob-blog', group_name=group, ip='127.0.0.1', port=18080,
                                     metadata={'rpc_port': '20881'})
        with patch.dict(os.environ, {'EASYJOB_NACOS_GROUP': group}), patch('app.rpc.blog_client.pool.reconcile', new_callable=AsyncMock):
            discovery = NacosPeerDiscovery(self.catalog)
            try:
                await publisher.register_instance(blog)
                await discovery.start()
                self.assertEqual(self.catalog.healthy_targets(), ('127.0.0.1:20881',))
                proxy = discovery.client.grpc_client_proxy
                observed = self.catalog.refreshed
                with patch.object(proxy.rpc_client, 'request', side_effect=TimeoutError('network query timed out')) as request:
                    for elapsed in (5, 10, 15, 20, 25, 31):
                        with patch('app.rpc.discovery.time', SimpleNamespace(monotonic=lambda: observed + elapsed)):
                            await discovery.refresh()
                            self.assertEqual(self.catalog.refreshed, observed)
                            expected = ('127.0.0.1:20881',) if elapsed <= 30 else ()
                            self.assertEqual(self.catalog.healthy_targets(), expected)
                    self.assertEqual(request.await_count, 6)
                    self.assertTrue(all(isinstance(call.args[0], ServiceQueryRequest) for call in request.await_args_list))
                    # The original API still reports the cached peer with the transport blocked.
                    cached = await discovery.client.list_instances(ListInstanceParam(
                        service_name='easyjob-blog', group_name=group, healthy_only=True, subscribe=False,
                    ))
                    self.assertEqual(len(cached), 1)
                    self.assertEqual(request.await_count, 6)
                await discovery.refresh()
                self.assertGreater(self.catalog.refreshed, observed)
            finally:
                await discovery.close()
                await publisher.shutdown()

    def setUp(self):
        self.catalog = Catalog()
        self.discovery = NacosPeerDiscovery(self.catalog)
        self.discovery.client = AsyncMock()
        self.discovery.client.grpc_client_proxy = SimpleNamespace(query_instance_of_service=AsyncMock())
        self.query = self.discovery.client.grpc_client_proxy.query_instance_of_service
        self.discovery.open = True
        self.discovery.subscribed = True
        self.blog = Instance(ip='127.0.0.1', port=8080, metadata={'rpc_port': '20881'})

    async def test_failed_direct_query_keeps_original_expiry(self):
        with patch('app.rpc.blog_client.pool.reconcile', new_callable=AsyncMock):
            self.query.return_value = Service(name='easyjob-blog', groupName=self.discovery.group, hosts=[self.blog])
            await self.discovery.refresh()
            self.query.assert_awaited_once_with('easyjob-blog', self.discovery.group, '', True)
            self.assertEqual(self.catalog.healthy_targets(), ('127.0.0.1:20881',))

            observed = self.catalog.refreshed
            self.query.side_effect = NacosException(500, 'offline')
            await self.discovery.refresh()
            self.assertEqual(self.catalog.refreshed, observed)
            self.catalog.refreshed -= 31
            self.assertEqual(self.catalog.healthy_targets(), ())

    async def test_empty_push_is_not_overwritten_by_older_direct_query(self):
        with patch('app.rpc.blog_client.pool.reconcile', new_callable=AsyncMock) as reconcile:
            await self.discovery.on_instances([self.blog])

            async def delayed_query(*_):
                await self.discovery.on_instances([])
                self.assertEqual(self.catalog.healthy_targets(), ())
                return Service(name='easyjob-blog', groupName=self.discovery.group, hosts=[self.blog])

            self.query.side_effect = delayed_query
            await self.discovery.refresh()
            self.assertEqual(self.catalog.healthy_targets(), ())
            reconcile.assert_awaited_with(())

    async def test_failed_client_creation_preserves_startup_error(self):
        with patch.dict(os.environ, {'EASYJOB_NACOS_PASSWORD': 'test-only'}), patch.object(
            NacosNamingService, 'create_naming_service', side_effect=NacosException(500, 'connection failed'),
        ) as create:
            discovery = NacosPeerDiscovery(self.catalog)
            with self.assertRaisesRegex(NacosException, 'connection failed'):
                await discovery.start()
            await discovery.close()
            self.assertEqual(create.await_args.args[0].log_level, logging.WARNING)

    async def test_failed_registration_shuts_down_without_deregistering(self):
        client = AsyncMock()
        client.register_instance.return_value = False
        with patch.dict(os.environ, {'EASYJOB_NACOS_PASSWORD': 'test-only'}), patch.object(
            NacosNamingService, 'create_naming_service', return_value=client,
        ):
            discovery = NacosPeerDiscovery(self.catalog)
            with self.assertRaisesRegex(RuntimeError, 'rejected'):
                await discovery.start()
            await discovery.close()
            client.deregister_instance.assert_not_awaited()
            client.shutdown.assert_awaited_once()
