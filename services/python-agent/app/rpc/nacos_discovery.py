"""Authoritative Nacos membership for the Blog RPC pool."""
import asyncio
import ipaddress
import logging
import os
import re
import socket

from v2.nacos import (
    ClientConfigBuilder,
    DeregisterInstanceParam,
    NacosException,
    NacosNamingService,
    RegisterInstanceParam,
    SubscribeServiceParam,
)

LOG = logging.getLogger(__name__)


class NacosPeerDiscovery:
    def __init__(self, catalog):
        self.catalog = catalog
        self.client = None
        self.registration = None
        self.subscribed = False
        self.group = os.getenv('EASYJOB_NACOS_GROUP', 'EASYJOB')
        self.subscription = SubscribeServiceParam(
            service_name='easyjob-blog', group_name=self.group, subscribe_callback=self.on_instances,
        )
        self.open = False

    async def start(self):
        try:
            ip = str(ipaddress.ip_address(self.catalog.address))
        except ValueError:
            loop = asyncio.get_running_loop()
            addresses = await loop.getaddrinfo(self.catalog.address, None, family=socket.AF_INET)
            ip = addresses[0][4][0]
        self.client = await NacosNamingService.create_naming_service(naming_config())
        registration = RegisterInstanceParam(
            service_name='easyjob-agent', group_name=self.group, ip=ip, port=self.catalog.port,
            metadata={'rpc_port': str(self.catalog.rpc_port)}, ephemeral=True,
        )
        if not await self.client.register_instance(registration):
            raise RuntimeError('Nacos rejected Agent instance registration')
        self.registration = registration
        self.open = True
        await self.refresh()

    async def on_instances(self, instances):
        if self.open:
            await self.catalog.publish(rpc_targets(instances))

    async def refresh(self):
        if not self.open:
            return
        if not self.subscribed:
            try:
                await self.client.subscribe(self.subscription)
                self.subscribed = True
            except (NacosException, OSError, TimeoutError):
                # The SDK installs the listener before attempting the network subscription.
                await self.unsubscribe()
                LOG.debug('Nacos Blog subscription is unavailable')
        before_query = self.catalog.generation
        try:
            instances = await query_instances(self.client, self.subscription.service_name, self.group)
            if self.open and self.catalog.generation == before_query:
                await self.catalog.publish(rpc_targets(instances))
        except (NacosException, OSError, TimeoutError) as unavailable:
            LOG.debug('Nacos Blog discovery failed (%s)', type(unavailable).__name__)

    async def unsubscribe(self):
        self.subscribed = False
        try:
            await self.client.unsubscribe(self.subscription)
        except (NacosException, OSError, TimeoutError):
            LOG.debug('Nacos Blog subscription is already unavailable')

    async def close(self):
        self.open = False
        if self.client is None:
            return
        if self.subscribed:
            await self.unsubscribe()
        try:
            if self.registration is not None:
                await self.client.deregister_instance(DeregisterInstanceParam(**self.registration.model_dump()))
        except (NacosException, OSError, TimeoutError):
            LOG.debug('Nacos registry already unavailable during shutdown')
        finally:
            client, self.client = self.client, None
            self.registration = None
            await client.shutdown()


def naming_config():
    # SDK 3.2.0 writes the authentication token at INFO level.
    config = (ClientConfigBuilder()
              .server_address(os.getenv('EASYJOB_NACOS_SERVER_ADDR', '127.0.0.1:8848'))
              .namespace_id(os.getenv('EASYJOB_NACOS_NAMESPACE', 'public'))
              .username(os.getenv('EASYJOB_NACOS_USERNAME', 'nacos'))
              .password(os.environ['EASYJOB_NACOS_PASSWORD'])
              .log_level(logging.WARNING)
              .timeout_ms(2000)
              .load_cache_at_start(False)
              .build())
    config.set_update_cache_when_empty(True)
    return config


async def query_instances(client, service, group):
    # In SDK 3.2.0 list_instances(subscribe=False) still falls back to the subscription cache.
    result = await client.grpc_client_proxy.query_instance_of_service(service, group, '', True)
    if result is None:
        raise NacosException(500, 'Nacos service query returned no membership')
    return [instance for instance in result.hosts if instance.healthy and instance.enabled and instance.weight > 0]


def rpc_targets(instances):
    peers = set()
    for instance in instances:
        if not (instance.healthy and instance.enabled and instance.weight > 0):
            continue
        try:
            port = int((instance.metadata or {}).get('rpc_port', ''))
        except (ValueError, TypeError):
            continue
        host = instance.ip
        if host and re.fullmatch(r'[a-zA-Z0-9.:-]+', host) and 0 < port <= 65535:
            peers.add(f'[{host}]:{port}' if ':' in host else f'{host}:{port}')
    return tuple(sorted(peers))
