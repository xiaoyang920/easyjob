"""Cross-process admission. Short transactions lock one existing control row."""
import asyncio
import logging
from collections import Counter
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import HTTPException
from redis.exceptions import RedisError

from app.clients.mysql_client import db
from app.clients.redis_client import redis_pool
from app.config import settings

log = logging.getLogger(__name__)
GRANTS_CHANNEL = 'easyjob:agent:admission:granted'
SWEEP_SECONDS = 1


class ExecutionAdmission:
    def __init__(self, database=db, notifications=redis_pool):
        self.db = database
        self.notifications = notifications
        self.waiters = {}
        self.watcher = None

    @asynccontextmanager
    async def idle_restart(self):
        """Fence new admissions across the idle check and process restart.

        A lease can precede its run row, so both must be checked while holding
        the same gate used by acquire(). Do not use executor expiry as proof
        that a running process is idle.
        """
        async with self.db.transaction():
            gate = await self.db.fetch_val('SELECT gate_id FROM agent_execution_gate WHERE gate_id=1 FOR UPDATE')
            if gate != 1:
                raise RuntimeError('Agent admission gate is unavailable; restart refused')
            runs = await self.db.fetch_val("SELECT COUNT(*) FROM agent_run WHERE status IN ('running','queued')")
            leases = await self.db.fetch_val('SELECT COUNT(*) FROM agent_execution_lease WHERE expires_at>UTC_TIMESTAMP(6)')
            if runs or leases:
                raise RuntimeError('Agent has running, preparing or queued requests; restart refused')
            yield

    async def acquire(self, uid):
        ticket = str(uuid4())
        waiter = asyncio.get_running_loop().create_future()
        inserting = False
        try:
            async with self.db.transaction():
                await self.db.fetch_val('SELECT gate_id FROM agent_execution_gate WHERE gate_id=1 FOR UPDATE')
                await self.db.execute('DELETE FROM agent_execution_lease WHERE expires_at<=UTC_TIMESTAMP(6)')
                pending = await self.db.fetch_val("SELECT COUNT(*) FROM agent_execution_lease WHERE state='waiting'")
                active = await self.db.fetch_val("SELECT COUNT(*) FROM agent_execution_lease WHERE state='active'")
                user_active = await self.db.fetch_val("SELECT COUNT(*) FROM agent_execution_lease WHERE state='active' AND user_id=:uid", {'uid': uid})
                ready = pending == 0 and active < settings.EXECUTION_GLOBAL_LIMIT and user_active < settings.EXECUTION_USER_LIMIT
                if not ready and pending >= settings.EXECUTION_QUEUE_LIMIT:
                    raise HTTPException(429, '智能助手队列已满，请稍后重试', headers={'Retry-After': '3'})
                if not ready:
                    self.waiters[ticket] = waiter
                inserting = True
                await self.db.execute("""INSERT INTO agent_execution_lease (ticket,user_id,state,expires_at)
                    VALUES (:ticket,:uid,:state,TIMESTAMPADD(SECOND,:ttl,UTC_TIMESTAMP(6)))""",
                    {'ticket': ticket, 'uid': uid, 'state': 'active' if ready else 'waiting',
                     'ttl': settings.RUN_TIMEOUT_SECONDS + 60 if ready else settings.EXECUTION_WAIT_SECONDS + 2})
            if ready: return ticket
            if self.watcher is None or self.watcher.done():
                self.watcher = asyncio.create_task(self.watch_queue(), name='agent-admission-queue')
            async with asyncio.timeout(settings.EXECUTION_WAIT_SECONDS):
                await waiter
            return ticket
        except BaseException as error:
            self.waiters.pop(ticket, None)
            if inserting:
                await asyncio.shield(self.release(ticket))
            if isinstance(error, TimeoutError):
                raise HTTPException(429, '智能助手繁忙，排队超时，请稍后重试', headers={'Retry-After': '3'}) from error
            raise
        finally:
            self.waiters.pop(ticket, None)

    async def release(self, ticket):
        if ticket:
            await self.db.execute('DELETE FROM agent_execution_lease WHERE ticket=:ticket', {'ticket': ticket})
            await self.check_queue()

    async def check_queue(self):
        try:
            await self.dispatch()
        except Exception:
            # A failed wake-up must not turn a committed release into a failure.
            log.exception('Agent admission queue check failed')

    async def live_leases(self):
        rows = await self.db.fetch_all("""SELECT ticket,user_id,state FROM agent_execution_lease
            WHERE expires_at>UTC_TIMESTAMP(6) ORDER BY created_at,ticket""")
        return [row._mapping for row in rows]

    @staticmethod
    def eligible(leases):
        active_by_user = Counter(row['user_id'] for row in leases if row['state'] == 'active')
        remaining = settings.EXECUTION_GLOBAL_LIMIT - sum(active_by_user.values())
        selected = []
        for row in leases:
            if remaining <= 0:
                break
            uid = row['user_id']
            if row['state'] == 'waiting' and active_by_user[uid] < settings.EXECUTION_USER_LIMIT:
                selected.append(row['ticket'])
                active_by_user[uid] += 1
                remaining -= 1
        return selected

    async def dispatch(self):
        leases = await self.live_leases()
        for row in leases:
            if row['state'] == 'active':
                self.wake(row['ticket'])
        # The unlocked read is only a cheap hint. All promotions are serialized
        # with fresh capacity and queue order under the original MySQL gate.
        if not self.eligible(leases):
            return
        async with self.db.transaction():
            gate = await self.db.fetch_val('SELECT gate_id FROM agent_execution_gate WHERE gate_id=1 FOR UPDATE')
            if gate != 1:
                return
            selected = self.eligible(await self.live_leases())
            for ticket in selected:
                await self.db.execute("""UPDATE agent_execution_lease SET state='active',
                    expires_at=TIMESTAMPADD(SECOND,:ttl,UTC_TIMESTAMP(6))
                    WHERE ticket=:ticket AND state='waiting' AND expires_at>UTC_TIMESTAMP(6)""",
                    {'ticket': ticket, 'ttl': settings.RUN_TIMEOUT_SECONDS + 60})
            # A timed-out request can delete its ticket while it is being selected.
            active = {row['ticket'] for row in await self.live_leases() if row['state'] == 'active'} if selected else set()
        granted = [ticket for ticket in selected if ticket in active]
        for ticket in granted:
            self.wake(ticket)
        if granted:
            try:
                async with asyncio.timeout(.5):
                    await self.notifications.get().publish(GRANTS_CHANNEL, ' '.join(granted))
            except (RedisError, OSError, TimeoutError):
                log.debug('Agent admission grant notification unavailable')

    def wake(self, ticket):
        waiter = self.waiters.get(ticket)
        if waiter is not None and not waiter.done():
            waiter.set_result(None)

    async def watch_queue(self):
        listener = asyncio.create_task(self.listen_for_grants())
        try:
            while self.waiters:
                await self.check_queue()
                await asyncio.sleep(SWEEP_SECONDS)
        finally:
            if self.watcher is asyncio.current_task():
                self.watcher = None
            listener.cancel()
            await asyncio.gather(listener, return_exceptions=True)

    async def listen_for_grants(self):
        while self.waiters:
            try:
                async with self.notifications.get().pubsub() as subscription:
                    async with asyncio.timeout(.5):
                        await subscription.subscribe(GRANTS_CHANNEL)
                    while self.waiters:
                        message = await subscription.get_message(ignore_subscribe_messages=True, timeout=1)
                        if message:
                            for ticket in message['data'].split():
                                self.wake(ticket)
            except (RedisError, OSError, TimeoutError):
                await asyncio.sleep(SWEEP_SECONDS)

    async def shutdown(self):
        if self.watcher is not None:
            self.watcher.cancel()
            await asyncio.gather(self.watcher, return_exceptions=True)
            self.watcher = None


execution_admission = ExecutionAdmission()
