"""Short-lived SSE events in Redis; MySQL owns execution and final results."""
import asyncio
import json
import logging
from contextlib import aclosing
from datetime import UTC, datetime
from hashlib import sha256

from redis.exceptions import RedisError

from app.clients.mysql_client import db
from app.clients.redis_client import redis_pool, stream_read_pool
from app.config import settings
from app.services.article_delivery import present_answer
from app.services.execution_admission import execution_admission
from app.services.run_repository import run_repository
from app.services.executor_heartbeat import maintain_executor
from app.services.stream_coalescing import coalesce_previews
from app.services.tracing import mark_error, traced

log = logging.getLogger(__name__)
CURSOR_PATTERN = r'^(?:[0-9]{1,20}|r:[0-9a-f]{32}:[1-9][0-9]{0,18})$'
DONE = 'data:[DONE]\n\n'
READ_WAIT_MS = 5000
RUN_CHANGED = 'data:[ERROR] 运行已变更，请重新加载会话\n\n' + DONE


def stream_key(rid, token):
    return f'agent:stream:{rid}:{token}'


def wire_frames(cursor, frame):
    yield f'id:{cursor}\n' + frame
    # Keep the data cursor for adapters/clients that ignore SSE id fields.
    yield f'data:__EVENT_ID__:{cursor}\n\n'


def final_frames(run):
    result = json.loads(run.get('result_json') or '{}')
    interruption = result.get('interrupted')
    if interruption and (interruption.get('kind') not in ('browser_takeover', 'browser_authorization')
                         or run['status'] == 'awaiting_browser_resume'):
        yield 'data:__INTERRUPTED__:' + json.dumps(interruption, ensure_ascii=False) + '\n\n'
    elif run['status'] == 'cancelled':
        yield 'data:__AGENT_EVENT__:{"version":1,"kind":"status","status":"cancelled"}\n\n'
    elif result.get('reply'):
        result = present_answer(result)
        for marker, value in [('__ARTICLES__:', result.get('articles', [])), ('__CITATIONS__:', result.get('citations', [])),
                              ('__EDITOR_EDITS__:', result.get('editor_edits', [])),
                              ('__REPLY__:', {'content': result['reply']})]:
            yield 'data:' + marker + json.dumps(value, ensure_ascii=False) + '\n\n'
        if result.get('draft_article_id'):
            yield 'data:__DRAFT_SAVED__:' + json.dumps({'draftArticleId': str(result['draft_article_id']), 'title': ''}) + '\n\n'
        from app.services.delivery_outcome import incomplete_delivery
        if incomplete_delivery(result):
            yield 'data:__AGENT_EVENT__:' + json.dumps({'version': 1, 'kind': 'status', 'status': 'error'}) + '\n\n'
        else:
            yield 'data:__PROGRESS__:done\n\n'
    else:
        yield 'data:[ERROR] ' + (result.get('failure_notice') or '运行已中断，请重新发起请求') + '\n\n'
    yield DONE


class StreamDelivery:
    def __init__(self, database=db, admission=execution_admission, repository=run_repository,
                 writers=redis_pool, readers=stream_read_pool):
        self.db, self.admission, self.repository = database, admission, repository
        self.writers, self.readers = writers, readers
        self.tasks = {}
        self.cleanup_tasks = set()

    def start(self, rid, token, source, ticket=None, replay=False):
        key = (rid, token)
        async def close_source():
            try:
                await source.aclose()
            finally:
                await asyncio.shield(self.admission.release(ticket))

        if replay or key in self.tasks:
            # The runtime only marks existing requests as replay. Replaying never
            # owns execution, even if Redis has already expired or lost the stream.
            task = asyncio.create_task(close_source())
            self.cleanup_tasks.add(task)
            def cleanup_done(completed):
                self.cleanup_tasks.discard(completed)
                if not completed.cancelled() and completed.exception():
                    log.error('重复订阅释放失败: run=%s', rid, exc_info=completed.exception())
            task.add_done_callback(cleanup_done)
            return

        sequence = 0
        publish_available = True

        async def publish(frame):
            nonlocal sequence, publish_available
            if not publish_available:
                return
            sequence += 1
            try:
                await self.append(rid, token, sequence, frame)
            except (RedisError, OSError, TimeoutError) as error:
                # Dropping later frames as well prevents clients seeing an answer
                # delta after a missing one. The execution must still settle.
                publish_available = False
                log.warning('流事件暂不可写，将使用运行结果恢复: run=%s (%s)', rid, type(error).__name__)

        async def persist_frames(span):
            try:
                config = {'configurable': {'run_id': rid, 'execution_token': token}}
                async with maintain_executor(self.repository, config):
                    async with aclosing(coalesce_previews(source, interval=settings.STREAM_COALESCE_MS / 1000)) as frames:
                        async for frame in frames:
                            await publish(frame)
            except asyncio.CancelledError:
                await asyncio.shield(self.finish_cancelled(rid, token, publish))
                raise
            except Exception as error:
                mark_error(span, error)
                log.exception('流式执行或事件持久化失败: run=%s', rid)
                await self.repository.fail(rid, token)
                try:
                    await publish('data:[ERROR] 运行中断，请查询会话结果\n\n')
                    await publish(DONE)
                except Exception: log.exception('终止事件保存失败: run=%s', rid)
            finally:
                try:
                    await close_source()
                finally:
                    self.tasks.pop(key, None)
        async def produce():
            with traced('agent.stream.execute', attributes={'easyjob.run.id': str(rid), 'easyjob.run.replay': replay}) as span:
                await persist_frames(span)
        self.tasks[key] = asyncio.create_task(produce(), name=f'agent-stream-{rid}')

    async def finish_cancelled(self, rid, token, publish):
        # Keep an explicit stop distinct from worker failure or process shutdown.
        try:
            async with asyncio.timeout(5):
                run = await self.repository.get(rid)
                if run and run['execution_token'] == token and run['status'] == 'cancelled':
                    await publish('data:__AGENT_EVENT__:{"version":1,"kind":"status","status":"cancelled"}\n\n')
                    await publish(DONE)
                else:
                    await self.repository.fail(rid, token)
        except Exception:
            log.exception('取消终止事件保存失败: run=%s', rid)

    async def append(self, rid, token, sequence, frame):
        key = stream_key(rid, token)
        ttl = 600 if frame == DONE else max(1800, settings.RUN_TIMEOUT_SECONDS + 60)
        async with asyncio.timeout(2):
            async with self.writers.get().pipeline(transaction=True) as batch:
                batch.xadd(key, {'data': frame}, id=f'{sequence}-0', maxlen=2000)
                batch.expire(key, ttl)
                await batch.execute()

    async def follow(self, rid, token, after='0'):
        after = str(after)
        generation = sha256(token.encode()).hexdigest()[:32]
        sequence = 0
        if after.startswith('r:'):
            _, previous_generation, offset = after.split(':')
            # A previous generation's partial answer cannot accept new deltas.
            sequence = int(offset) if generation == previous_generation else None
        elif int(after) or (rid, token) not in self.tasks:
            rows = await self.legacy_rows(rid, token, int(after))
            if rows or int(after):
                async for frame in self.follow_legacy(rid, token, int(after), rows):
                    yield frame
                return

        key = stream_key(rid, token)
        block = None
        while True:
            retry_delay = sequence is None
            if sequence is not None:
                try:
                    # Each subscriber has its own cursor. Blocking reads use a
                    # separate pool so they cannot starve normal Redis commands.
                    batches = await self.readers.get().xread(
                        {key: f'{sequence}-0'}, count=100, block=block,
                    )
                except (RedisError, OSError, TimeoutError):
                    retry_delay = True
                else:
                    events = batches[0][1] if batches else []
                    for event_id, fields in events:
                        if event_id != f'{sequence + 1}-0':
                            # The cache was trimmed or lost. Do not deliver a
                            # partial suffix as though the prefix were present.
                            sequence = None
                            retry_delay = True
                            break
                        sequence += 1
                        frame = fields['data']
                        for message in wire_frames(f'r:{generation}:{sequence}', frame):
                            yield message
                        if frame == DONE:
                            return
                    if events and sequence is not None:
                        continue

            run = await self.current_run(rid, token)
            if run is None:
                yield RUN_CHANGED
                return
            if run['status'] != 'running':
                for frame in final_frames(run):
                    yield frame
                return
            if block is not None or retry_delay:
                yield ': keepalive\n\n'
            if retry_delay:
                await asyncio.sleep(READ_WAIT_MS / 1000)
            block = READ_WAIT_MS

    async def legacy_rows(self, rid, token, after):
        return await self.db.fetch_all('''SELECT event_id,data FROM agent_stream_frame
            WHERE run_id=:rid AND execution_token=:token AND event_id>:after ORDER BY event_id LIMIT 100''',
            {'rid': rid, 'token': token, 'after': after})

    async def follow_legacy(self, rid, token, after, rows):
        idle = 0
        while True:
            for row in rows:
                after = int(row._mapping['event_id'])
                frame = row._mapping['data']
                for message in wire_frames(after, frame):
                    yield message
                if frame == DONE:
                    return
            if rows:
                idle = 0
            else:
                idle += 1
                run = await self.current_run(rid, token)
                if run is None:
                    yield RUN_CHANGED
                    return
                if run['status'] != 'running' and idle >= 8:
                    for frame in final_frames(run):
                        yield frame
                    return
                if idle % 40 == 0:
                    yield ': keepalive\n\n'
                await asyncio.sleep(.25)
            rows = await self.legacy_rows(rid, token, after)

    async def current_run(self, rid, token):
        run = await self.repository.get(rid)
        if not run or run['execution_token'] != token:
            return None
        now = datetime.now(UTC).replace(tzinfo=None)  # MySQL stores these UTC timestamps without a zone.
        if run['status'] == 'running' and (run['deadline'] <= now
                or run.get('executor_lease_until') is not None and run['executor_lease_until'] <= now):
            await self.repository.expire_existing(run['conversation_id'], run['user_id'], rid)
            run = await self.repository.get(rid)
        return run if run and run['execution_token'] == token else None

    async def shutdown(self):
        tasks = [*self.tasks.values(), *self.cleanup_tasks]
        if not tasks: return
        _, pending = await asyncio.wait(tasks, timeout=5)
        for task in pending: task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


stream_delivery = StreamDelivery()
