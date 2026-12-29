"""Independent, opt-in reliability probes for the disposable check_stack environment."""
import hashlib
import json
import math
import os
import signal
import subprocess
import time
from pathlib import Path


def verify(db, report, users):
    db.ping(reconnect=True)
    with db.cursor() as c:
        deadline = time.monotonic()+45
        while True:
            c.execute('SELECT COUNT(*) FROM article_collab_session WHERE snapshot_due_at IS NOT NULL')
            if not c.fetchone()[0]:
                break
            if time.monotonic() > deadline:
                raise TimeoutError('Idle checkpoint did not catch up')
            time.sleep(.25)
        c.execute('SELECT head_version,batch_seq,snapshot_doc_json,snapshot_doc_hash FROM article_collab_session')
        (version, count, doc, digest), = c.fetchall()
        assert version == report['version'] and digest == report['hash'] == hashlib.sha256(doc.encode()).hexdigest()
        c.execute('SELECT batch_seq,base_version,version,user_id,client_id,op_id,steps_json,doc_hash '
                  'FROM article_collab_op ORDER BY batch_seq')
        rows = c.fetchall()
        assert len(rows) == count and rows[-1][-1] == digest
        assert {r[3] for r in rows} == set(range(1, users+1))
        assert len({r[4:6] for r in rows}) == count
        previous = 0
        for index, (seq, base, head, _, _, _, steps, _) in enumerate(rows, 1):
            assert seq == index and base == previous and head == base + len(json.loads(steps))
            previous = head
        assert previous == version
        # Opening a room advances the revision lock once. No test ends the
        # room, publishes content, or writes back to the single-user payload.
        c.execute('''SELECT r.lock_version,r.state,r.payload FROM article_revision r
                     JOIN article_collab_session s ON r.collab_session_id=s.session_id
                     AND r.lock_version=s.revision_lock_version WHERE r.revision_id=5''')
        lock, state, payload = c.fetchone()
        assert (lock, state) == (1, 0)
        assert json.loads(payload)['content'] == '<p>仅供测试</p><p><strong>协作加粗</strong></p>'
    print(f'MySQL matches all clients: version={version} batches={count} sha256={digest}', flush=True)


def restart(control, name, server, start, ready, probe):
    # Pause only our own disposable child while Chromium sends an edit. A crash
    # before its ACK must not drop that pending edit or apply it twice.
    (_, process), port = server
    if process.poll() is not None:
        raise RuntimeError(f'{name} exited before fault injection')
    process.send_signal(signal.SIGSTOP)
    try:
        (control/f'{name}.paused').touch()
        limit = time.monotonic() + 6
        while not (control/f'{name}.sent').exists():
            if probe.poll() is not None or time.monotonic() >= limit:
                raise TimeoutError(f'No pending submit for {name}')
            time.sleep(.01)
    finally:
        process.kill()
        process.wait(timeout=10)
    print(f'{name} terminated with an unacknowledged submit', flush=True)
    time.sleep(2)
    ready(start(), port)
    (control/f'{name}.restarted').touch()


def enable_aof(cache, tmp):
    # Exercise migration of existing logins on the disposable server, before a crash.
    assert Path(cache.config_get('dir')['dir']).resolve() == tmp.resolve()
    assert cache.config_get('appendonly')['appendonly'] == 'no'
    cache.config_set('appendonly', 'yes')
    deadline = time.monotonic()+25
    while time.monotonic() < deadline:
        state = cache.info('persistence')
        if state['aof_enabled'] and not state['aof_rewrite_in_progress'] and not state['aof_rewrite_scheduled']:
            assert state['aof_last_bgrewrite_status'] == state['aof_last_write_status'] == 'ok'
            print('Live AOF migration with existing sessions verified', flush=True)
            return
        time.sleep(.1)
    raise TimeoutError('AOF rewrite did not finish')


def lock_counts(db):
    # Global counters are meaningful only for this isolated disposable MySQL.
    with db.cursor() as c:
        c.execute("SHOW GLOBAL STATUS WHERE Variable_name IN ('Innodb_row_lock_waits','Innodb_row_lock_time')")
        counters = {name:int(value) for name, value in c.fetchall()}
        # MySQL 8 does not provide Innodb_deadlocks via SHOW GLOBAL STATUS.
        c.execute("SELECT SUM(SUM_ERRORS) FROM performance_schema.events_statements_summary_by_digest "
                  "WHERE SCHEMA_NAME=DATABASE() AND DIGEST_TEXT LIKE '%article_collab_%'")
        counters['collab_statement_errors'] = int(c.fetchone()[0] or 0)
        return counters


def sql_counts(db):
    # Only statement counts, never user content or query parameters.
    with db.cursor() as c:
        c.execute("""SELECT DIGEST_TEXT, COUNT_STAR
                     FROM performance_schema.events_statements_summary_by_digest
                     WHERE SCHEMA_NAME=DATABASE() AND DIGEST_TEXT LIKE 'SELECT %article_collab_%'""")
        counts = dict(head=0, roles=0, ops=0, retry=0, membership=0, presence=0, inbox=0, other=0)
        for sql, count in c.fetchall():
            sql = sql.lower().replace('`', '')
            if sql.startswith('select snapshot_batch_seq from article_collab_session'):
                continue  # harness sampler
            if 'article_collab_inbox' in sql:
                kind = 'inbox'
            elif 'nick_name' in sql:
                kind = 'presence'
            elif 'article_collab_op' in sql:
                kind = 'retry' if 'request_hash' in sql else 'ops'
            elif 'article_collab_node' in sql:
                kind = 'membership'
            elif 'owner_id' in sql:
                kind = 'head'
            elif 'member_role' in sql:
                kind = 'roles'
            else:
                kind = 'other'
            counts[kind] += int(count)
        return counts


def write_counts(db):
    # Measure temporary inbox write amplification separately from log and head updates.
    with db.cursor() as c:
        c.execute("""SELECT DIGEST_TEXT, SUM_ROWS_AFFECTED, COUNT_STAR
                     FROM performance_schema.events_statements_summary_by_digest
                     WHERE SCHEMA_NAME=DATABASE() AND DIGEST_TEXT LIKE '%article_collab_%'""")
        counts = dict(enqueued=0, removed=0, rejected=0, logged=0, session=0, delete_calls=0)
        for sql, rows, calls in c.fetchall():
            sql = sql.lower().replace('`', '')
            if 'article_collab_inbox' in sql:
                if sql.startswith('delete'):
                    counts['delete_calls'] += int(calls)
                for command, key in [('insert','enqueued'),('delete','removed'),('update','rejected')]:
                    if sql.startswith(command):
                        counts[key] += int(rows)
            elif 'article_collab_op' in sql and sql.startswith('insert'):
                counts['logged'] += int(rows)
            elif 'article_collab_session' in sql and sql.startswith('update'):
                counts['session'] += int(rows)
        return counts


def exercise(mode, cwd, tmp, env, db, ready, stop, blog, start_blog, mysql, start_mysql, redis_fault=None, peer=None):
    seconds = int(os.getenv('COLLAB_STRESS_SECONDS', '1800')) if mode == 'soak' else 0
    if mode == 'soak' and seconds < 1:
        raise ValueError('Use a positive duration')
    control = tmp/'control'
    control.mkdir()
    deadline = time.monotonic() + seconds + 240
    proc = subprocess.Popen(['node', 'tests/probes/collab-stack.mjs'], cwd=cwd,
                            env=dict(env, COLLAB_STRESS=mode, TEST_CONTROL=str(control),
                                     COLLAB_STRESS_SECONDS=str(seconds)))
    targets = {'blog': (blog, start_blog), 'mysql': (mysql, start_mysql)} if mode == 'faults' else {}
    failed_node = None
    baseline = None
    measured = False
    checkpoints = []
    next_sample = 0
    try:
        while proc.poll() is None:
            if mode == 'soak' and baseline is None and (control/'begin').exists():
                before_locks = lock_counts(db)
                baseline = sql_counts(db)
                before_writes = write_counts(db)
                (control/'measuring').touch()
            if baseline is not None and not measured and (control/'end').exists():
                counts = {k:v-baseline[k] for k,v in sql_counts(db).items()}
                print('Collaboration SELECTs', sum(counts.values()), counts, flush=True)
                writes = {k:v-before_writes[k] for k,v in write_counts(db).items()}
                print('Collaboration rows affected', writes, flush=True)
                print('Isolated MySQL locks', {k:v-before_locks[k] for k,v in lock_counts(db).items()}, flush=True)
                (control/'measured').touch()
                assert counts['head'] > 0, 'Missing MySQL statement instrumentation'
                measured = True
            if mode == 'soak' and time.monotonic() >= next_sample:
                next_sample = time.monotonic()+.5
                with db.cursor() as c:
                    c.execute('SELECT snapshot_batch_seq FROM article_collab_session')
                    row = c.fetchone()
                    if row and row[0] and (not checkpoints or row[0] != checkpoints[-1]):
                        checkpoints.append(row[0])
                        print('Observed checkpoint at batch', row[0], flush=True)
            if time.monotonic() > deadline:
                raise TimeoutError('Chromium stress probe timed out')
            if redis_fault and (control/'redis.migrate').exists() and not (control/'redis.durable').exists():
                enable_aof(redis_fault[1], tmp)
                (control/'redis.durable').touch()
            if redis_fault and (control/'redis.kill').exists():
                # Only the child launched in this temporary directory may be interrupted.
                cache, _, restart_cache, port = redis_fault
                assert cache.poll() is None and (tmp/'appendonlydir').is_dir()
                cache.kill()
                cache.wait(timeout=10)
                (control/'redis.down').touch()
                while not (control/'redis.restart').exists():
                    if proc.poll() is not None or time.monotonic() > deadline:
                        raise TimeoutError('Missing Redis restart request')
                    time.sleep(.05)
                ready(restart_cache(aof=True), port)
                (control/'redis.up').touch()
                redis_fault = None
            if mode == 'leader' and failed_node is None and (control/'leader.request').exists():
                with db.cursor() as c:
                    c.execute('SELECT DISTINCT n.instance_id,n.node_name FROM article_collab_op o '
                              'JOIN article_collab_node n ON o.processor_id=n.instance_id')
                    (failed_node, node), = c.fetchall()
                assert node in ('a','b')
                (_, victim), port = blog if node == 'a' else peer[0]
                launch = start_blog if node == 'a' else peer[1]
                # Stop only the elected child. Wait for an unacknowledged ticket
                # from the surviving socket before terminating its processor.
                victim.send_signal(signal.SIGSTOP)
                try:
                    (control/('leader.'+node)).touch()
                    until = time.monotonic()+5
                    with db.cursor() as c:
                        while True:
                            c.execute('SELECT COUNT(*) FROM article_collab_inbox WHERE base_version=5 AND source_id<>%s',
                                      (failed_node,))
                            if c.fetchone()[0]:
                                break
                            if time.monotonic() >= until:
                                raise TimeoutError('Missing queued edit from surviving node')
                            time.sleep(.01)
                finally:
                    victim.kill()
                    victim.wait(timeout=10)
                print('Killed elected child', node, 'with a queued edit', flush=True)
                ready(launch(),port)
                (control/'leader.restarted').touch()
            for name in list(targets):
                if (control/f'{name}.request').exists():
                    server, start = targets.pop(name)
                    restart(control, name, server, start, ready, proc)
            time.sleep(.05)
        if proc.returncode:
            raise subprocess.CalledProcessError(proc.returncode, proc.args)
        if mode == 'soak' and not measured:
            raise AssertionError('SQL measurement incomplete')
        if redis_fault:
            raise RuntimeError('Missing Redis fault')
        if targets:
            raise RuntimeError('Missing faults: ' + ', '.join(targets))
        report = json.loads((control/'result.json').read_text())
        verify(db, report, int(env['TEST_USERS']))
        if mode == 'leader':
            assert failed_node
            with db.cursor() as c:
                c.execute('SELECT processor_id FROM article_collab_op WHERE base_version=5')
                (replacement,), = c.fetchall()
                assert replacement and replacement != failed_node
                print('Different leased processor committed the pending edit exactly once', flush=True)
        if env.get('TEST_QUEUE') and mode == 'soak':
            with db.cursor() as c:
                c.execute('SELECT COUNT(DISTINCT processor_id), COUNT(*)-COUNT(processor_id), '
                          'SUM(submitted_hash<>request_hash) FROM article_collab_op')
                processors, missing, mapped = c.fetchone()
                assert processors == 1 and not missing, 'Expected a single processor for the entire document'
                c.execute('SELECT COUNT(*) FROM article_collab_inbox')
                assert not c.fetchone()[0], 'Queue not drained'
                print('Unique processor verified, mapped inserts:', mapped, flush=True)
                c.execute('SELECT version,CAST(UNIX_TIMESTAMP(created_at)*1000 AS UNSIGNED) '
                          'FROM article_collab_op WHERE MOD(version,%s)=0 ORDER BY version', (int(env['TEST_USERS']),))
                inserted = dict(c.fetchall())
                for version, created in inserted.items():
                    print('Last insert', version, created, flush=True)
                # Same host only. MySQL records statement time, not COMMIT time.
                stages = report['stages']
                assert [row[0] for row in stages] == list(inserted)
                samples = [(typed, sent, inserted[v]-start, received, shown, checked)
                           for v, start, typed, sent, received, shown, checked in stages]
                for key, values in zip(('input','sent','insert','receive','visible','checked'), zip(*samples)):
                    print('Stage ms', key, dict(zip(('p50','p95','max'),
                          (sorted(values)[math.ceil(len(values)*p)-1] for p in (.5,.95,1)))), flush=True)
    finally:
        stop(proc)
