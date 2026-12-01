"""Nacos RPC peer membership. Native gRPC writes are never retried at another instance."""
import asyncio
import hashlib
import os
import time


class Catalog:
    def __init__(self):
        self.enabled = os.getenv('SERVICE_DISCOVERY_ENABLED', 'false').lower() == 'true'
        self.address = os.getenv('EASYJOB_NACOS_ADVERTISE_IP') or os.getenv('SERVICE_ADVERTISE_HOST', '127.0.0.1')
        self.port = int(os.getenv('AGENT_HTTP_PORT', '8000'))
        self.rpc_port = int(os.getenv('AGENT_RPC_BIND', '127.0.0.1:50051').rsplit(':', 1)[1])
        self.refresh_task = None
        self.nacos = None
        self.peers = ()
        self.refreshed = -1000.0
        self.generation = 0

    async def start(self):
        if not self.enabled or self.refresh_task is not None:
            return
        from .nacos_discovery import NacosPeerDiscovery
        self.nacos = NacosPeerDiscovery(self)
        try:
            await self.nacos.start()
        except BaseException:
            await self.close()
            raise
        self.refresh_task = asyncio.create_task(self.refresh_loop(), name='nacos-rpc-discovery')

    async def refresh_loop(self):
        from .blog_client import pool
        while True:
            await asyncio.sleep(5)
            await self.refresh()
            await pool.reconcile(self.healthy_targets())

    async def refresh(self):
        if self.nacos is not None:
            await self.nacos.refresh()

    def healthy_targets(self):
        return self.peers if time.monotonic() - self.refreshed <= 30 else ()

    async def publish(self, peers):
        self.peers = peers
        self.refreshed = time.monotonic()
        self.generation += 1
        from .blog_client import pool
        await pool.reconcile(peers)

    async def target(self, user_id):
        peers = self.healthy_targets()
        if not peers:
            raise RuntimeError('No healthy Blog instance')
        return max(peers, key=lambda peer: hashlib.sha256(f'{user_id}:{peer}'.encode()).digest())

    async def close(self):
        if self.refresh_task is not None:
            self.refresh_task.cancel()
            await asyncio.gather(self.refresh_task, return_exceptions=True)
            self.refresh_task = None
        self.peers = ()
        if self.nacos is not None:
            await self.nacos.close()
            self.nacos = None


catalog = Catalog()
