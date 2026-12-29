"""Run the pilot through Auth, Gateway, Blog, Agent and Chromium on loopback only."""
import hashlib
from http.client import HTTPConnection
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path

import pymysql
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]
AGENT = ROOT / 'services/python-agent'
HOST = '127.0.0.1'


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=12)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def ports(count):
    with ExitStack() as stack:
        sockets = [stack.enter_context(socket.socket()) for _ in range(count)]
        for handle in sockets:
            handle.bind((HOST, 0))
        return [handle.getsockname()[1] for handle in sockets]


def seed(db, password, stress, acceptance, users_count):
    with db.cursor() as c:
        users = ['作者', '编辑', '读者', '未入选'] if not stress else ['作者'] + [f'编辑{i}' for i in range(2, users_count+1)]
        if acceptance:
            users = users[:2]
        for uid, name in enumerate(users, 1):
            c.execute("""INSERT INTO user_info(user_id,nick_name,email,password,join_time,sex,status,
                total_coin_count,current_coin_count,theme,role,article_count,follower_count,following_count,data_source)
                VALUES(%s,%s,%s,%s,NOW(),2,1,0,0,1,1,0,0,0,'evaluation')""",
                      (uid, name, f'pilot-{uid}@example.invalid', password))
        if acceptance:
            c.execute("INSERT INTO category(category_id,category_name) VALUES(98123,'协作验收')")
            db.commit()
            return
        payload = json.dumps(dict(title='内测文章', contentType=1,
                                  content='<p>仅供测试</p><p><strong>协作加粗</strong></p>'), ensure_ascii=False)
        c.execute("""INSERT INTO article_revision(revision_id,article_id,version_no,author_id,state,payload,
                     content_hash,is_current,deleted,lock_version) VALUES(5,42,1,1,0,%s,%s,1,0,0)""",
                  (payload, hashlib.sha256(payload.encode()).hexdigest()))
    db.commit()


def main():
    mysql = Path(os.getenv('MYSQL_HOME', Path.home()/'.local/mysql-8.0.46'))
    redis = os.getenv('REDIS_SERVER') or shutil.which('redis-server')
    if not redis:
        raise RuntimeError('Set REDIS_SERVER to a local Redis executable')
    stress = os.getenv('COLLAB_STRESS', '')
    users_count = int(os.getenv('COLLAB_STRESS_USERS', '5')) if stress == 'soak' else 5
    if not 2 <= users_count <= 48:
        raise ValueError('COLLAB_STRESS_USERS must be between 2 and 48')
    if stress not in ('', 'soak', 'faults', 'redis', 'leader'):
        raise ValueError('COLLAB_STRESS must be soak, faults, redis or leader')
    chaos = stress == 'redis'
    burst = stress == 'soak' and os.getenv('COLLAB_STRESS_BURST') == '1'
    if chaos:
        users_count = 2
    live = not stress and os.getenv('EASYJOB_COLLAB_LIVE') == '1'
    acceptance_cluster = os.getenv('COLLAB_CLUSTER_ACCEPTANCE') == '1'
    cluster = acceptance_cluster or (bool(stress) and os.getenv('COLLAB_STRESS_CLUSTER') == '1')
    dynamic = os.getenv('COLLAB_DYNAMIC_MEMBERSHIP') == '1'
    ordered = os.getenv('COLLAB_DOCUMENT_QUEUE') == '1'
    if stress == 'leader' and not ordered:
        raise ValueError('Leader probe requires the document queue')
    if ordered and (not dynamic or not stress):
        raise ValueError('The queue probe requires stress mode with dynamic membership')
    if chaos and not dynamic:
        raise ValueError('Redis probe requires a dynamic cluster')
    if dynamic and not cluster:
        raise ValueError('Dynamic membership requires cluster mode')
    history = acceptance_cluster and os.getenv('COLLAB_WORKTREE_UI') == '1'
    acceptance = acceptance_cluster or os.getenv('COLLAB_DOCKER_ACCEPTANCE') == '1'
    if acceptance and (stress or live):
        raise ValueError('Docker acceptance uses two disposable accounts and a deterministic model')
    if live:
        local = {**dotenv_values(AGENT/'.env'), **dotenv_values(AGENT/'.env.runtime.local')}
        key = os.getenv('DEEPSEEK_API_KEY') or local.get('DEEPSEEK_API_KEY')
        url = os.getenv('DEEPSEEK_BASE_URL') or local.get('DEEPSEEK_BASE_URL') or 'https://api.deepseek.com/v1'
        if not key or url.rstrip('/') not in ('https://api.deepseek.com', 'https://api.deepseek.com/v1'):
            raise RuntimeError('The live test requires an official DeepSeek key and endpoint')
    sql, cache, engine, auth, blog, rpc, gateway, agent, ui, unused, blog2, rpc2, gateway2 = ports(13)
    with ExitStack() as stack:
        tmp = Path(stack.enter_context(tempfile.TemporaryDirectory(dir='/tmp')))
        if dynamic:
            import redis as redis_client
        if acceptance:
            # Reuse the deployed build, never its data, sessions or runtime secrets.
            for service, name in [('auth', 'auth-service'), ('blog', 'blog-service'), ('gateway', 'gateway')]:
                if cluster and service == 'blog':
                    continue
                subprocess.run(['docker', 'cp', f'easyjob-container-{service}-1:/app/app.jar',
                                tmp/f'{name}.jar'], check=True)
            if not history:
                subprocess.run(['docker', 'cp', 'easyjob-container-web-1:/usr/share/nginx/html', tmp/'web'], check=True)
        # Avoid Vite invalidating dev chunks while dozens of tabs import the same lazy route.
        if history or stress in ('soak', 'leader', 'faults'):
            subprocess.run(['node', 'node_modules/vite/bin/vite.js', 'build', '--outDir', tmp/'web'],
                           cwd=ROOT/'frontend', env={**os.environ,'VITE_COLLAB_ENABLED':'true',
                                                     'VITE_EDITOR_ENGINE':'tiptap'}, check=True)
        # Only forward the minimal toolchain environment. Never load developer DB credentials.
        base = {k: os.environ[k] for k in ('PATH', 'HOME', 'JAVA_HOME', 'LANG', 'PLAYWRIGHT_BROWSERS_PATH') if k in os.environ}
        keys = tmp / 'keys'
        subprocess.run([sys.executable, ROOT/'scripts/generate-auth-keys.py', keys], env=base, check=True)
        password, login, service, control, secret = [secrets.token_hex(24) for _ in range(5)]
        env = dict(base, PYTHON_DOTENV_DISABLED='1', EASYJOB_CI='1', SPRING_PROFILES_ACTIVE='ci',
                   MYSQL_HOST=HOST, MYSQL_PORT=str(sql), MYSQL_USER='pilot', MYSQL_PASSWORD=password, MYSQL_DB='collab_ci',
                   MYSQL_URL=f'jdbc:mysql://{HOST}:{sql}/collab_ci?serverTimezone=GMT%2B8&allowPublicKeyRetrieval=true&useSSL=false',
                   REDIS_HOST=HOST, REDIS_PORT=str(cache), REDIS_DB='0', REDIS_STACK_HOST=HOST, REDIS_STACK_PORT=str(cache),
                   SERVICE_DISCOVERY_ENABLED='false', SPRING_CLOUD_NACOS_DISCOVERY_ENABLED='false',
                   AUTH_PORT=str(auth), GATEWAY_PORT=str(gateway), SERVER_ADDRESS=HOST,
                   AUTH_PRIVATE_KEY_FILE=str(keys/'auth-private.json'), GATEWAY_PUBLIC_KEY_FILE=str(keys/'gateway-public.json'),
                   AUTH_SERVICE_KEY=service, EASYJOB_AUTH_ENABLED='true', EASYJOB_AUTH_SERVICE_KEY=service,
                   EASYJOB_AUTH_BASE_URL=f'http://{HOST}:{auth}', EASYJOB_AUTH_JWKS_URI=f'http://{HOST}:{auth}/api/auth/jwks',
                   EASYJOB_AUTH_GATEWAY_PRIVATE_KEY_FILE=str(keys/'gateway-private.json'),
                   EASYJOB_AUTH_GATEWAY_PUBLIC_KEY_FILE=str(keys/'gateway-public.json'),
                   EASYJOB_AUTH_BLOG_PRIVATE_KEY_FILE=str(keys/'blog-delegation-private.json'),
                   AUTH_DELEGATION_ENABLED='true', BLOG_DELEGATION_PUBLIC_KEY_FILE=str(keys/'blog-delegation-public.json'),
                   AUTH_SERVICE_BASE_URL=f'http://{HOST}:{auth}', AUTH_SERVICE_CHECK_KEY=service,
                   GATEWAY_IDENTITY_PUBLIC_KEY_FILE=str(keys/'gateway-public.json'),
                   AGENT_SERVICE_KEY=control, JWT_SECRET_KEY=secrets.token_hex(32),
                   BLOG_RPC_PORT=str(rpc), BLOG_RPC_TARGET=f'{HOST}:{rpc}', AGENT_RPC_ENABLED='false',
                   AGENT_RPC_TARGET=f'{HOST}:{unused}', ES_HOST=HOST, ES_PORT=str(unused),
                   MAIL_HOST=HOST, MAIL_USERNAME='ci@example.invalid', MAIL_PASSWORD='unused',
                   RABBITMQ_HOST=HOST, RABBITMQ_PORT=str(unused), SPRING_RABBITMQ_LISTENER_SIMPLE_AUTO_STARTUP='false',
                   LANGFUSE_TRACING_ENABLED='false', DEEPSEEK_API_KEY='offline-test-key', ZHIPUAI_API_KEY='unused',
                   DEEPSEEK_BASE_URL=f'http://{HOST}:{unused}/v1', DEEPSEEK_TOOLS_BASE_URL=f'http://{HOST}:{unused}/v1',
                   DASHSCOPE_API_KEY='unused', COLLAB_ENGINE_SECRET=secret, COLLAB_ENGINE_PORT=str(engine))
        def launch(name, command, environment, cwd=tmp):
            log = stack.enter_context((tmp/f'{name}.log').open('wb'))
            proc = subprocess.Popen(command, env=environment, cwd=cwd, stdout=log, stderr=subprocess.STDOUT)
            stack.callback(stop, proc)
            return name, proc

        def ready(server, port):
            name, process = server
            for _ in range(450):
                if process.poll() is not None:
                    break
                try:
                    with socket.create_connection((HOST, port), .25):
                        print(name, 'listening', flush=True)
                        return
                except OSError:
                    time.sleep(.2)
            lines = (tmp/f'{name}.log').read_text(errors='replace').splitlines()
            # Report exception names only. No child logs, credentials or request bodies in stdout.
            errors = [line.split(':')[0][:110] if not line.startswith('Caused by:') else line.split(':')[1][:100]
                      for line in lines if line.startswith('Caused by:') or 'Error:' in line]
            raise RuntimeError(f'{name} failed to start: {errors[-4:]}')

        init = tmp/'init.sql'
        init.write_text(f"""ALTER USER 'root'@'localhost' IDENTIFIED BY '{secrets.token_hex(32)}';
CREATE DATABASE collab_ci CHARACTER SET utf8mb4;
CREATE USER 'pilot'@'127.0.0.1' IDENTIFIED BY '{password}';
GRANT ALL ON collab_ci.* TO 'pilot'@'127.0.0.1';
GRANT SELECT ON performance_schema.events_statements_summary_by_digest TO 'pilot'@'127.0.0.1';
""")
        db_args = [mysql/'bin/mysqld', '--no-defaults', f'--basedir={mysql}', f'--datadir={tmp}/data',
                   '--mysqlx=OFF', '--bind-address=127.0.0.1', f'--socket={tmp}/db.sock', '--skip-name-resolve',
                   '--innodb-buffer-pool-size=64M', '--secure-file-priv=NULL']
        subprocess.run(db_args+['--initialize-insecure'], cwd=tmp, env=base, check=True, stderr=subprocess.DEVNULL)
        database = launch('mysql', db_args+[f'--port={sql}', f'--init-file={init}'], base)
        ready(database, sql)
        def start_redis(aof=False):
            return launch('redis', [str(Path(redis).resolve()), '--bind', HOST, '--port', str(cache),
                                    '--save', '', '--appendonly', 'yes' if aof else 'no',
                                    '--appendfsync', 'everysec'], base)
        cache_server = start_redis()
        ready(cache_server, cache)
        if chaos:
            proxy_port, = ports(1)
            ready(launch('redis-proxy', [sys.executable, ROOT/'services/collab-engine/redis_proxy.py',
                                         str(proxy_port), str(cache)], base), proxy_port)
        ready(launch('engine', ['node', '--experimental-strip-types', ROOT/'services/collab-engine/server.mjs'],
                     dict(base, COLLAB_ENGINE_PORT=str(engine), COLLAB_ENGINE_SECRET=secret), ROOT), engine)
        for module in ('evaluation.ci_bootstrap', 'app.migrate', 'app.migrate'):
            subprocess.run([sys.executable, '-m', module], env=env, cwd=AGENT, check=True)
        db = stack.enter_context(pymysql.connect(host=HOST, port=sql, user='pilot', password=password,
                                                 database='collab_ci', autocommit=True))
        seed(db, login, stress, acceptance, users_count)

        def java(name, *args, suffix='', **extra):
            if acceptance and not (cluster and name=='blog-service'):
                jar = tmp/f'{name}.jar'
            else:
                jar, = (ROOT/'services'/name/'target/collab-check').glob('*.jar')
            return launch(name+suffix, ['java', '-Xmx512m', '-jar', jar, *args], dict(env, **extra))

        def start_blog(node='a', http=blog, provider=rpc):
            pilots = ','.join(map(str, range(1, users_count+1))) if stress else '1,2,3'
            flags = ['--easyjob.collab.cluster-enabled=true', '--easyjob.collab.nodes=a,b',
                     f'--easyjob.collab.node={node}'] if cluster else []
            if dynamic:
                # All processes intentionally share the same logical deployment name.
                flags = ['--easyjob.collab.cluster-enabled=true', '--easyjob.collab.dynamic-membership=true',
                         '--easyjob.collab.node=' + (node if stress == 'leader' else 'blog')]
            if ordered:
                flags.append('--easyjob.collab.document-queue=true')
            if chaos and node == 'b':
                flags.append(f'--spring.data.redis.port={proxy_port}')
            return java('blog-service', *flags, f'--server.port={http}', '--easyjob.collab.enabled=true',
                  f'--easyjob.collab.pilot-users={pilots}', f'--easyjob.collab.engine-port={engine}',
                  f'--easyjob.websocket.allowed-origins=http://{HOST}:{ui}',
                  '--spring.config.location='+(ROOT/'services/blog-service/src/main/resources/application-example.yml').as_uri(),
                  suffix='' if node=='a' else '-'+node, BLOG_RPC_PORT=str(provider))

        def start_gateway(http, target, suffix=''):
            limits = {'GATEWAY_LOGIN_LIMIT': str(users_count)} if burst else {}
            instances = [('auth', auth), ('blog', target), ('agent', agent)]
            return java('gateway', f'--server.port={http}',
                        *[f'--spring.cloud.discovery.client.simple.instances.easyjob-{name}[0].uri=http://{HOST}:{port}'
                          for name, port in instances], suffix=suffix, **limits)

        servers = [(java('auth-service'), auth), (start_blog(), blog), (start_gateway(gateway, blog), gateway)]
        if cluster:
            servers.extend([(start_blog('b', blog2, rpc2), blog2), (start_gateway(gateway2, blog2, '-b'), gateway2)])
        for proc, port in servers:
            ready(proc, port)
        ready(servers[1][0], rpc)
        probe_env = dict(base, VITE_API_PROXY=f'http://{HOST}:{gateway}', TEST_UI_PORT=str(ui), TEST_LOGIN=login)
        if acceptance and os.getenv('COLLAB_TEST_LONG') == '1':
            probe_env['COLLAB_TEST_LONG'] = '1'
        if history:
            probe_env['TEST_HISTORY'] = '1'
        if cluster:
            probe_env['TEST_SECOND_GATEWAY'] = str(gateway2)
        if dynamic:
            redis_connection = stack.enter_context(redis_client.Redis(host=HOST, port=cache, socket_timeout=3))
            observer = stack.enter_context(redis_connection.pubsub())
            observer.subscribe('easyjob:collab:v1')
            assert observer.get_message(timeout=5)['type'] == 'subscribe'
            print('Extra Redis observer subscribed without a vote', flush=True)
        if dynamic and history:
            probe_env['TEST_MEMBERSHIP'] = '1'
        if burst:
            probe_env['TEST_BURST'] = '1'
        if acceptance or stress in ('soak', 'leader', 'faults'):
            probe_env['COLLAB_WEB_DIST'] = str(tmp/'web')
        if stress:
            probe_env['TEST_USERS'] = str(users_count)
            if ordered:
                probe_env['TEST_QUEUE'] = '1'
            from stress_stack import exercise
            exercise(stress, ROOT/'frontend', tmp, probe_env, db, ready, stop, servers[1], start_blog,
                     (database, sql), lambda: launch('mysql', db_args+[f'--port={sql}'], base),
                     peer=(servers[3], lambda: start_blog('b', blog2, rpc2)) if stress == 'leader' else None,
                     redis_fault=(cache_server[1], redis_connection, start_redis, cache) if chaos else None)
            return
        # Start the Agent only once its background jobs can reach the Blog RPC provider.
        ready(launch('agent', [sys.executable, '-m', 'evaluation.collab_http', str(agent)],
                    dict(env, COLLAB_TEST_GATE=str(tmp) if acceptance else '', EASYJOB_COLLAB_LIVE='1' if live else '0',
                         DEEPSEEK_API_KEY=key if live else 'offline-test-key', RABBITMQ_HOST='',
                         DEEPSEEK_BASE_URL='https://api.deepseek.com/v1' if live else env['DEEPSEEK_BASE_URL']), AGENT), agent)
        try:
            command = ['node', 'tests/probes/collab-stack.mjs']
            if dynamic and history:
                from membership_stack import exercise
                exercise(command, ROOT/'frontend', probe_env, tmp, db, start_blog, ports, ready, stop)
            else:
                subprocess.run(command, cwd=ROOT/'frontend', check=True, timeout=140, env=probe_env)
        except subprocess.SubprocessError:
            for name in ('gateway', 'blog-service', 'agent', 'gateway-b', 'blog-service-b'):
                if not (tmp/f'{name}.log').exists():
                    continue
                lines = (tmp/f'{name}.log').read_text(errors='replace').splitlines()
                traces = [m.group() for line in lines if (m := re.search(
                    r'agent_api_failed [\w= /.-]+|\w+(?:Exception|Error)\b|File "[^"]+\.py", line \d+, in \w+|probe: [\w ]+', line))]
                print(name, traces[-14:], flush=True)
            raise
        tools = re.findall(r'probe: tool (\w+)', (tmp/'agent.log').read_text(errors='replace'))
        assert 'read_editor' in tools and 'propose_editor_edits' in tools, tools
        print('DeepSeek' if live else 'Fixture', 'tools', tools, flush=True)
        with db.cursor() as c:
            c.execute("SELECT user_id,status,auth_sid,auth_version FROM agent_run")
            runs = c.fetchall()
            assert len(runs) == 1 and runs[0][:2] == (1, 'succeeded') and runs[0][2] and runs[0][3] is not None
            if acceptance:
                c.execute("SELECT state,collab_session_id,JSON_UNQUOTE(JSON_EXTRACT(payload,'$.content')) "
                          "FROM article_revision WHERE author_id=1 AND is_current=1")
                rows = c.fetchall()
                assert len(rows) == 1 and rows[0][:2] == (1, None), 'Expected one unbound pending revision'
                c.execute("SELECT COUNT(*) FROM article_review_log WHERE action='submit' AND actor_id=1")
                assert c.fetchone() == (1,)
                c.execute("SELECT state,share_token,schema_version,snapshot_doc_json FROM article_collab_session")
                sessions = c.fetchall()
                assert len(sessions) == 1 and sessions[0][:2] == ('CLOSED', None)
                expected = json.loads((tmp/'expected.json').read_text())
                assert json.loads(sessions[0][3]) == expected, 'Final snapshot differs from the browser'
                # Compare semantic documents. Jsoup may normalize the HTML serialization.
                conn = HTTPConnection(HOST, engine, timeout=5)
                try:
                    conn.request('POST', '/internal/doc/codec',
                                 json.dumps(dict(html=rows[0][2], version=sessions[0][2])),
                                 {'Authorization': 'Bearer '+secret, 'Content-Type': 'application/json'})
                    response = conn.getresponse()
                    assert response.status == 200
                    assert json.loads(json.load(response)['doc']) == expected, 'Submitted HTML differs from the browser'
                finally:
                    conn.close()
                if history:
                    c.execute('SELECT title,doc_hash,doc_json,saved_by FROM article_collab_version ORDER BY version')
                    versions = c.fetchall()
                    # Both restores keep the state they replace, even when its text matches an older version.
                    assert [v[0] for v in versions] == ['双人初稿', '恢复前自动保留', '恢复前自动保留']
                    assert all(v[3] == 1 and hashlib.sha256(v[2].encode()).hexdigest() == v[1] for v in versions)
                    assert versions[0][1] == versions[2][1] != versions[1][1]
                    assert '恢复前修改' in versions[1][2] and '恢复前修改' not in versions[0][2]
                    print('Verified named version and both pre-restore backups', flush=True)
                print('Verified pending HTML, closed session, invalidated link and one submission', flush=True)
                return
            c.execute('SELECT user_id FROM article_collab_op ORDER BY batch_seq')
            assert c.fetchall() == ((2,), (1,), (1,))
        print('Verified owner session, single run and editor/apply/undo database order', flush=True)


if __name__ == '__main__':
    main()
