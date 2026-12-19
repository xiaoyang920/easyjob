"""Exact read-through caching for authorized queries. Never cache execution state."""
import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import re
from time import monotonic, time
from typing import Literal
from uuid import uuid4
from weakref import WeakValueDictionary

from redis.exceptions import RedisError

from app.config import settings
from app.services.tracing import traced

# Claim and publish are atomic across Agent processes. Both keys share a Redis
# hash slot. An expired or invalidated leader must not overwrite a newer result.
_CLAIM = """
if ARGV[2] == 'wait' and redis.call('EXISTS', KEYS[2]) == 1 then return 0 end
local value = redis.call('GET', KEYS[1])
if value and ARGV[2] ~= 'refresh' and redis.call('PTTL', KEYS[1]) > 0 then return value end
if redis.call('SET', KEYS[2], ARGV[1], 'NX', 'EX', 30) then return 1 end
if ARGV[2] == 'refresh' then return {value or ''} end
return 0
"""
_FINISH = """
if redis.call('GET', KEYS[2]) ~= ARGV[1] then return 0 end
if ARGV[2] ~= '' then redis.call('SET', KEYS[1], ARGV[2], 'EX', ARGV[3]) end
return redis.call('DEL', KEYS[2])
"""
_REMOVE_BAD = """
if redis.call('GET', KEYS[1]) == ARGV[1] then return redis.call('DEL', KEYS[1]) end
return 0
"""
_REFRESH = re.compile(r'刷新|重新[查搜读]|重新(?:检索|获取)|再查一[下遍次]|实时|不(?:要)?(?:使?用|走)缓存|强制更新|'
                      r'\b(?:refresh|live|real[- ]time|no cache)\b', re.I)
_MAX_BYTES = 256 * 1024


def refresh_requested(state):
    return bool(state.get('refresh_requested') or
                _REFRESH.search(state.get('request_goal') or state.get('user_message') or ''))


@dataclass(frozen=True)
class CachePolicy:
    scope: Literal['run', 'session', 'user', 'global']
    ttl: int
    version: int = 1

    def __post_init__(self):
        if (self.scope not in ('run', 'session', 'user', 'global') or type(self.ttl) is not int
                or not 1 <= self.ttl <= 86400 or type(self.version) is not int or self.version < 1):
            raise ValueError('Invalid tool cache scope, TTL or version')

    def key(self, state, name, args):
        uid = state.get('user_id')
        if not uid or state.get('private_context') or state.get('browser_session_id'):
            return None
        if state.get('run_only_web') and self.scope != 'run':
            return None
        identity = [] if self.scope == 'global' else [uid]
        if self.scope in ('session', 'run'):
            scope_id = state.get('conversation_id' if self.scope == 'session' else 'run_id')
            if not scope_id:
                return None
            identity.append(scope_id)
        try:
            raw = json.dumps([name, self.version, self.ttl, self.scope, identity, args],
                             sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
            return 'easyjob:agent:tool:v1:{' + hashlib.sha256(raw.encode()).hexdigest() + '}'
        except (TypeError, ValueError):
            return None


def _serialize(value, observed):
    try:
        raw = json.dumps([observed, value], ensure_ascii=False, allow_nan=False, separators=(',', ':'))
        return raw if len(raw.encode()) <= _MAX_BYTES else ''
    except (TypeError, ValueError):
        return ''


async def _command(operation):
    try:
        async with asyncio.timeout(0.3):
            return await operation
    except (RedisError, OSError, UnicodeError):
        return None


class ToolCache:
    def __init__(self, redis=None):
        self.redis = redis
        # A cold burst on one key must not open a socket per waiter. Never
        # serialize unrelated keys or hold a permit during the origin query.
        self._claims = WeakValueDictionary()

    async def invalidate(self, state, name, args, policy):
        """Evict exactly one known query and fence any pending fill."""
        key = policy.key(state, name, args)
        if key and self.redis is not None:
            return await _command(self.redis.delete(key, key + ':lock'))

    async def read(self, state, name, args, policy, load, valid):
        """Return (raw data, optional cache receipt). Authorization belongs before this call."""
        if not policy or not settings.TOOL_CACHE_ENABLED or self.redis is None:
            return await load(), None
        key = policy.key(state, name, args)
        if not key:
            return await load(), None
        with traced('agent.tool_cache', attributes={'easyjob.tool.name': name, 'cache.scope': policy.scope,
                                                   'cache.ttl_seconds': policy.ttl}) as span:
            def receipt(status, observed):
                age = max(0, int(time() - observed))
                span.set_attribute('cache.status', status)
                span.set_attribute('cache.age_seconds', age)
                return {'status': status, 'scope': policy.scope, 'age_seconds': age,
                        'observed_at': datetime.fromtimestamp(observed, timezone.utc).isoformat()}

            mode = 'refresh' if refresh_requested(state) else 'read'
            previous = None
            token = uuid4().hex
            deadline = monotonic() + 5
            gate = self._claims.setdefault(key, asyncio.Semaphore(4))
            delay = 0.025
            waited = False
            while True:
                try:
                    async with asyncio.timeout(max(0, deadline - monotonic())):
                        async with gate:
                            raw = await _command(self.redis.eval(_CLAIM, 2, key, key + ':lock', token, mode))
                except TimeoutError:
                    raw = None
                if raw == 1:
                    break
                # A concurrent refresh may fail or be cancelled. Ordinary reads
                # can still use the old value, but refresh callers must not.
                if isinstance(raw, list):
                    previous, mode, raw = raw[0], 'wait', 0
                elif mode == 'wait' and raw == previous:
                    mode, raw = 'refresh', 0
                if raw is None or (raw == 0 and monotonic() >= deadline):
                    span.set_attribute('cache.status', 'bypass')
                    return await load(), None
                if raw == 0:
                    waited = True
                    await asyncio.sleep(delay)
                    delay = min(0.25, delay * 2)
                    continue
                try:
                    observed, value = json.loads(raw)
                    # Redis owns expiry. Allow small clock differences between workers.
                    if (type(observed) in (int, float) and 0 < observed <= time() + 5
                            and valid(value)):
                        return value, receipt('coalesced' if waited else 'hit', observed)
                except (ValueError, TypeError, RecursionError):
                    pass
                await _command(self.redis.eval(_REMOVE_BAD, 1, key, raw))
                span.set_attribute('cache.status', 'invalid')
                return await load(), None

            payload = ''
            try:
                value = await load()
                observed = time()
                if valid(value):
                    payload = _serialize(value, observed)
            finally:
                written = await _command(self.redis.eval(
                    _FINISH, 2, key, key + ':lock', token, payload, policy.ttl))
            if not payload or not written:
                span.set_attribute('cache.status', 'not_stored')
                return value, None
            return value, receipt('miss', observed)


tool_cache = ToolCache()
