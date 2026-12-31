"""Runtime admin switches for Agent tool capabilities, backed by Redis when available."""
import asyncio
from dataclasses import dataclass
from time import monotonic
from typing import Callable

from fastapi import HTTPException
from redis.exceptions import RedisError

from app.config import settings

REDIS_KEY = 'easyjob:agent:capability_overrides:v1'
_SYNC_INTERVAL_SECONDS = 2.0
_REDIS_TIMEOUT_SECONDS = 0.3


@dataclass(frozen=True)
class CapabilitySwitchSpec:
    key: str
    label: str
    description: str
    visibility: str
    env_enabled: Callable[[], bool]


MANAGED_CAPABILITIES: tuple[CapabilitySwitchSpec, ...] = (
    CapabilitySwitchSpec(
        key='web_search',
        label='联网搜索',
        description='允许 AI 搜索公开网页、读取指定网页正文以及回读联网来源。关闭后全站对话均仅查站内。',
        visibility='run_only',
        env_enabled=lambda: bool(settings.AGENT_WEB_SEARCH_ENABLED),
    ),
    CapabilitySwitchSpec(
        key='private_tools',
        label='私有账号工具总开关',
        description='控制所有需要登录身份的个人业务查询（硬币、订单、收藏、通知、装扮等）。关闭后统一拦截。',
        visibility='private',
        env_enabled=lambda: bool(settings.PRIVATE_TOOLS_ENABLED),
    ),
    CapabilitySwitchSpec(
        key='coin_read',
        label='硬币余额查询',
        description='允许 AI 查询当前登录用户的可用硬币余额。',
        visibility='private',
        env_enabled=lambda: bool(settings.PRIVATE_TOOLS_ENABLED and settings.COINS_ENABLED),
    ),
    CapabilitySwitchSpec(
        key='order_read',
        label='硬币商城订单查询',
        description='允许 AI 查询当前登录用户的硬币商城购买与兑换记录。',
        visibility='private',
        env_enabled=lambda: bool(settings.PRIVATE_TOOLS_ENABLED and settings.ORDERS_ENABLED),
    ),
    CapabilitySwitchSpec(
        key='favorites_read',
        label='我的收藏查询',
        description='允许 AI 查询当前登录用户收藏的文章列表。',
        visibility='private',
        env_enabled=lambda: bool(settings.PRIVATE_TOOLS_ENABLED and settings.FAVORITES_ENABLED),
    ),
    CapabilitySwitchSpec(
        key='notification_read',
        label='站内通知查询',
        description='允许 AI 查询当前登录用户的未读数与站内通知记录。',
        visibility='private',
        env_enabled=lambda: bool(settings.PRIVATE_TOOLS_ENABLED and settings.NOTIFICATIONS_ENABLED),
    ),
    CapabilitySwitchSpec(
        key='decoration_read',
        label='装扮资产查询',
        description='允许 AI 查询当前登录用户的头像挂件与装扮资产。',
        visibility='private',
        env_enabled=lambda: bool(settings.PRIVATE_TOOLS_ENABLED),
    ),
)

MANAGED_BY_KEY = {spec.key: spec for spec in MANAGED_CAPABILITIES}


def _tools_for(capability_key: str) -> list[dict[str, str]]:
    if capability_key == 'web_search':
        return [
            {'name': 'web_search', 'label': '搜索公开网页'},
            {'name': 'read_webpage', 'label': '读取公开网页正文'},
        ]
    from app.tools.public_queries import BUSINESS_TOOLS
    if capability_key == 'private_tools':
        return [
            {'name': spec.name, 'label': spec.label}
            for spec in BUSINESS_TOOLS.values()
            if spec.visibility == 'private'
        ]
    return [
        {'name': spec.name, 'label': spec.label}
        for spec in BUSINESS_TOOLS.values()
        if spec.capability == capability_key
    ]


class CapabilitySwitches:
    def __init__(self):
        self._overrides: dict[str, bool] = {}
        self._last_sync = 0.0

    def reset(self):
        self._overrides.clear()
        self._last_sync = 0.0

    def is_enabled(self, key: str, env_default: bool) -> bool:
        return bool(env_default and self._overrides.get(key, True))

    def _redis(self):
        from app.services.tool_cache import tool_cache
        return tool_cache.redis

    async def sync(self, *, force: bool = False):
        redis = self._redis()
        if redis is None:
            return
        now = monotonic()
        if not force and now - self._last_sync < _SYNC_INTERVAL_SECONDS:
            return
        try:
            async with asyncio.timeout(_REDIS_TIMEOUT_SECONDS):
                raw = await redis.hgetall(REDIS_KEY)
        except (RedisError, OSError, TimeoutError):
            return
        parsed: dict[str, bool] = {}
        for k, v in (raw or {}).items():
            key = k.decode() if isinstance(k, bytes) else str(k)
            val = v.decode() if isinstance(v, bytes) else str(v)
            if key in MANAGED_BY_KEY and val in ('0', '1'):
                parsed[key] = val == '1'
        self._overrides = parsed
        self._last_sync = now

    async def set_enabled(self, key: str, enabled: bool) -> list[dict]:
        spec = MANAGED_BY_KEY.get(key)
        if spec is None:
            raise HTTPException(404, '未知的能力标识')
        if enabled and not spec.env_enabled():
            raise HTTPException(409, '该能力在服务端环境变量中未开启，无法通过控制台强制启用')
        redis = self._redis()
        if redis is not None:
            try:
                async with asyncio.timeout(1.0):
                    if enabled:
                        await redis.hdel(REDIS_KEY, key)
                    else:
                        await redis.hset(REDIS_KEY, key, '0')
            except (RedisError, OSError, TimeoutError):
                raise HTTPException(503, '能力开关存储暂不可用，请稍后重试') from None
        if enabled:
            self._overrides.pop(key, None)
        else:
            self._overrides[key] = False
        self._last_sync = monotonic()
        return self.list_items()

    def list_items(self) -> list[dict]:
        items = []
        private_master = self.is_enabled('private_tools', settings.PRIVATE_TOOLS_ENABLED)
        for spec in MANAGED_CAPABILITIES:
            env_ok = spec.env_enabled()
            own_enabled = self.is_enabled(spec.key, env_ok)
            effective = own_enabled if spec.key in ('web_search', 'private_tools') else bool(own_enabled and private_master)
            items.append({
                'key': spec.key,
                'label': spec.label,
                'description': spec.description,
                'visibility': spec.visibility,
                'envEnabled': env_ok,
                'enabled': own_enabled,
                'effectiveEnabled': effective,
                'tools': _tools_for(spec.key),
            })
        return items


capability_switches = CapabilitySwitches()
