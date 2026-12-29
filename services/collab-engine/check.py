"""Run the isolated socket test. Uses only a disposable loopback MySQL instance."""
import json, os, socket, subprocess, tempfile, secrets, time, shutil
from pathlib import Path
from contextlib import ExitStack
from urllib.request import Request, urlopen

root = Path(__file__).resolve().parents[2]
os.chdir(root)
mysql = Path(os.environ.get('MYSQL_HOME',Path.home()/'.local/mysql-8.0.46'))
maven = os.environ.get('MVN') or shutil.which('mvn') or '/Applications/IntelliJ IDEA.app/Contents/plugins/maven-plugin/lib/maven3/bin/mvn'

def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        return str(sock.getsockname()[1])

def terminate(p):
    if p.poll() is None:
        p.terminate()
        p.wait(timeout=20)

def start(cmd,port):
    p=subprocess.Popen(cmd,env=env)
    stack.callback(terminate,p)
    for _ in range(200):
        if p.poll() is not None: raise RuntimeError('Fixture failed to start')
        try:
            with socket.create_connection(('127.0.0.1',int(port)),timeout=.2): return
        except OSError: time.sleep(.1)
    raise TimeoutError('Fixture not ready')

with tempfile.TemporaryDirectory(dir='/tmp') as tmp, ExitStack() as stack:
    directory=Path(tmp)
    password=secrets.token_hex(24)
    init=directory/'init.sql'
    init.write_text("ALTER USER 'root'@'localhost' IDENTIFIED BY '"+secrets.token_hex(32)+"';\n"
                    "CREATE DATABASE collab_test CHARACTER SET utf8mb4;\n"
                    "CREATE USER 'pilot'@'127.0.0.1' IDENTIFIED BY '"+password+"';\n"
                    "GRANT ALL ON collab_test.* TO 'pilot'@'127.0.0.1';\n")
    env=dict(os.environ,EASYJOB_COLLAB_FIXTURE='local-test',TEST_MYSQL_PORT=free_port(),
             TEST_MYSQL_PASSWORD=password,COLLAB_ENGINE_SECRET=secrets.token_hex(32),
             COLLAB_ENGINE_PORT=free_port())
    while env['COLLAB_ENGINE_PORT'] == env['TEST_MYSQL_PORT']:
        env['COLLAB_ENGINE_PORT']=free_port()
    db=[str(mysql/'bin/mysqld'),'--no-defaults','--basedir='+str(mysql),'--datadir='+tmp+'/data',
        '--mysqlx=OFF','--bind-address=127.0.0.1','--socket='+tmp+'/db.sock','--skip-name-resolve',
        '--innodb-buffer-pool-size=64M','--secure-file-priv=NULL']
    subprocess.run(db+['--initialize-insecure'],check=True)
    start(db+['--port='+env['TEST_MYSQL_PORT'],'--init-file='+str(init)],env['TEST_MYSQL_PORT'])
    start(['node','--experimental-strip-types','services/collab-engine/server.mjs'],env['COLLAB_ENGINE_PORT'])
    codec_request = Request(
        'http://127.0.0.1:' + env['COLLAB_ENGINE_PORT'] + '/internal/doc/codec',
        data=b'{"version":3,"html":"<p>ready</p>"}',
        headers={'Authorization': 'Bearer ' + env['COLLAB_ENGINE_SECRET'], 'Content-Type': 'application/json'},
    )
    with urlopen(codec_request, timeout=20) as response:
        assert json.loads(response.read())['doc']
    subprocess.run([maven,'-o','-pl','services/blog-service','-am','-Dtest=DraftDrainTest,DraftBroadcastTest,DraftPilotTest,DraftCollabIntegrationTest,ArticleRevisionTests',
        '-Dsurefire.failIfNoSpecifiedTests=false','-Deasyjob.build.directory='+tmp+'/build','test'],env=env,check=True)
