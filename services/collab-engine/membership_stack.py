"""Exercise scale-out, abrupt loss and replacement against disposable Blog processes only."""
import subprocess
import time
import uuid


def exercise(command, cwd, env, tmp, db, start_blog, ports, ready, stop):
    def roster():
        with db.cursor() as c:
            c.execute('SELECT instance_id FROM article_collab_node WHERE expires_at>UTC_TIMESTAMP(3)')
            return {row[0] for row in c.fetchall()}

    probe = subprocess.Popen(command, cwd=cwd, env=env)
    deadline = time.monotonic() + 180

    def until(check, label):
        limit = min(time.monotonic()+50, deadline)
        while not check():
            if probe.poll() is not None:
                raise subprocess.CalledProcessError(probe.returncode or 1, command)
            if time.monotonic() > limit:
                raise TimeoutError(label)
            time.sleep(.05)

    def launch(name):
        http, rpc = ports(2)
        server = start_blog(name, http, rpc)
        ready(server, http)
        return server[1]

    try:
        until((tmp/'scale-out').exists, 'two initial editors')
        original = roster()
        assert len(original) == 2
        third = launch('c')
        until(lambda: len(roster()) == 3, 'new registration')
        extra, = roster()-original
        (tmp/'scaled').touch()
        # Add a lease between prepare and the last ACK. A real JVM startup
        # could exceed the ACK timeout and mask a missing final roster check.
        until((tmp/'voting').exists, 'remote ACK paused')
        joining = str(uuid.uuid4())
        with db.cursor() as c:
            c.execute("INSERT INTO article_collab_node(instance_id,node_name,expires_at) "
                      "VALUES (%s,'joining',TIMESTAMPADD(SECOND,15,UTC_TIMESTAMP(3)))", (joining,))
            (tmp/'joined').touch()
            until((tmp/'rolled-back').exists, 'submission rejected after membership change')
            c.execute("SELECT COUNT(*) FROM article_review_log WHERE action='submit'")
            assert c.fetchone() == (0,)
            c.execute("SELECT COUNT(*) FROM article_revision r JOIN article_collab_session s "
                      "ON r.collab_session_id=s.session_id WHERE r.state=0 AND s.state='ACTIVE' "
                      "AND s.share_token IS NOT NULL")
            assert c.fetchone() == (1,)
            c.execute("DELETE FROM article_collab_node WHERE instance_id=%s", (joining,))
        (tmp/'clean').touch()
        until((tmp/'crash-idle').exists, 'three-node restore')
        # The crashed node stays in the current roster even with zero local writers.
        third.kill()
        third.wait(timeout=10)
        (tmp/'crashed').touch()
        until((tmp/'missing-vote').exists, 'missing vote rejected')
        replacement = launch('replacement')
        until(lambda: bool(roster()-original-{extra}), 'replacement registered')
        until(lambda: extra not in roster(), 'expired registration retired')
        assert len(roster()) == 3 and original <= roster()
        (tmp/'replaced').touch()
        until((tmp/'scale-in').exists, 'replacement voted')
        stop(replacement)
        until(lambda: roster() == original, 'graceful deregistration')
        (tmp/'scaled-in').touch()
        print('Leased membership 2 -> 3 -> crash -> replacement -> 2 verified', flush=True)
        if probe.wait(timeout=max(1, deadline-time.monotonic())):
            raise subprocess.CalledProcessError(probe.returncode, command)
    finally:
        stop(probe)
