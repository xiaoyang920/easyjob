from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException

from app.config import settings
from app.security.capabilities import blocked_query_capabilities
from app.security.delegation import current_identity
from app.services.capability_switches import REDIS_KEY, capability_switches


class FakeRedis:
    def __init__(self):
        self.hashes = {}

    async def hgetall(self, key):
        return dict(self.hashes.get(key, {}))

    async def hset(self, key, field, value):
        self.hashes.setdefault(key, {})[field] = value

    async def hdel(self, key, field):
        self.hashes.get(key, {}).pop(field, None)


class CapabilitySwitchesTests(IsolatedAsyncioTestCase):
    def setUp(self):
        capability_switches.reset()
        self.redis = FakeRedis()
        self.enterContext(patch.object(capability_switches, '_redis', return_value=self.redis))
        self.enterContext(patch.multiple(
            settings,
            AGENT_WEB_SEARCH_ENABLED=True,
            PRIVATE_TOOLS_ENABLED=True,
            COINS_ENABLED=True,
            ORDERS_ENABLED=True,
            FAVORITES_ENABLED=True,
            NOTIFICATIONS_ENABLED=True,
        ))
        self.addCleanup(capability_switches.reset)
        self.addCleanup(current_identity.reset, current_identity.set({'user_id': 7, 'sid': 'a' * 64, 'version': 1}))

    async def test_toggle_persists_to_redis_and_blocks_capability(self):
        state = {'user_id': 7}
        self.assertNotIn('web_search', blocked_query_capabilities(state))
        self.assertNotIn('coin_read', blocked_query_capabilities(state))

        items = await capability_switches.set_enabled('web_search', False)
        web_item = next(item for item in items if item['key'] == 'web_search')
        self.assertFalse(web_item['enabled'])
        self.assertFalse(web_item['effectiveEnabled'])
        self.assertEqual({'web_search': '0'}, self.redis.hashes.get(REDIS_KEY))
        self.assertIn('web_search', blocked_query_capabilities(state))

        # Reloading from Redis in another worker preserves the disabled state.
        capability_switches.reset()
        await capability_switches.sync(force=True)
        self.assertIn('web_search', blocked_query_capabilities(state))

        # Re-enabling removes the override and restores access.
        await capability_switches.set_enabled('web_search', True)
        self.assertNotIn('web_search', blocked_query_capabilities(state))
        self.assertEqual({}, self.redis.hashes.get(REDIS_KEY, {}))

    async def test_private_master_switch_cascades_to_private_capabilities(self):
        state = {'user_id': 7}
        items = await capability_switches.set_enabled('private_tools', False)
        coin_item = next(item for item in items if item['key'] == 'coin_read')
        self.assertTrue(coin_item['enabled'])
        self.assertFalse(coin_item['effectiveEnabled'])
        blocked = blocked_query_capabilities(state)
        self.assertIn('coin_read', blocked)
        self.assertIn('order_read', blocked)
        self.assertIn('favorites_read', blocked)

    async def test_cannot_force_enable_env_disabled_capability(self):
        with patch.object(settings, 'COINS_ENABLED', False):
            with self.assertRaises(HTTPException) as ctx:
                await capability_switches.set_enabled('coin_read', True)
            self.assertEqual(409, ctx.exception.status_code)
