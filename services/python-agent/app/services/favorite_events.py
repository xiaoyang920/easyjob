"""Consume committed Blog invalidations. The database revision remains authoritative."""
import asyncio
from contextlib import suppress
from hashlib import sha256
import json
import logging

from app.config import settings
from app.services.tool_cache import tool_cache
from app.services.tracing import traced

log = logging.getLogger(__name__)
QUEUE = 'easyjob.agent.favorites.changed.v1'
# Revisions use decimal text. Lua numbers cannot compare all MySQL BIGINTs exactly.
_ADVANCE = """
local old = redis.call('GET', KEYS[1])
local new = ARGV[1]
if old and (string.len(old) > string.len(new) or
   (string.len(old) == string.len(new) and old >= new)) then return 0 end
redis.call('SET', KEYS[1], new, 'EX', 900)
return 1
"""


def revision_key(uid):
    return 'easyjob:agent:favorites:v1:' + sha256(str(uid).encode()).hexdigest()


async def advance(redis, uid, revision, reason):
    with traced('agent.favorites.invalidate', attributes={'cache.reason': reason}) as span:
        async with asyncio.timeout(1):
            changed = await redis.eval(_ADVANCE, 1, revision_key(uid), str(revision))
        span.set_attribute('cache.status', 'invalidated' if changed else 'duplicate')
        return bool(changed)


async def consume(message, redis):
    try:
        event = json.loads(message.body)
        if not isinstance(event, dict) or any(type(event.get(k)) is not int or not 0 < event[k] < 2**63
                                              for k in ('userId', 'revision')):
            raise ValueError()
    except (ValueError, RecursionError):
        log.warning('Ignoring malformed favorites invalidation')
        await message.reject(requeue=False)
        return
    # On Redis or transport failure the outer loop closes the channel. The
    # broker requeues the unacked delivery and retry uses bounded backoff.
    await advance(redis, event['userId'], event['revision'], 'favorites_changed')
    await message.ack()


async def _listen(redis, connect):
    delay = 1
    while True:
        try:
            connection = await connect(
                host=settings.RABBITMQ_HOST, port=settings.RABBITMQ_PORT,
                login=settings.RABBITMQ_USERNAME, password=settings.RABBITMQ_PASSWORD,
                virtualhost=settings.RABBITMQ_VHOST, timeout=5)
            async with connection:
                channel = await connection.channel()
                await channel.set_qos(prefetch_count=16)
                queue = await channel.declare_queue(QUEUE, durable=True)
                async with queue.iterator() as messages:
                    async for message in messages:
                        await consume(message, redis)
                        delay = 1
        except Exception as error:
            log.warning('Favorites invalidation consumer retrying in %ss (%s)', delay, type(error).__name__)
        await asyncio.sleep(delay)
        delay = min(60, delay * 2)


async def stop_consumer(task):
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task


def start_consumer(cleanup):
    if (settings.FAVORITES_ENABLED and settings.PRIVATE_TOOLS_ENABLED and settings.TOOL_CACHE_ENABLED
            and settings.RABBITMQ_HOST and tool_cache.redis is not None):
        # Fail during startup if the image is incomplete. Broker outages still retry.
        from aio_pika import connect
        task = asyncio.create_task(_listen(tool_cache.redis, connect), name='favorites-invalidation')
        cleanup.push_async_callback(stop_consumer, task)
