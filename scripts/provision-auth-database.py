"""Create owned least-privilege local runtime users. Maintenance credentials stay separate.

Never prints passwords or SQL. Only users recorded in the ignored manifest are changed.
"""
import argparse,json,os,secrets,sys
from pathlib import Path
import pymysql,yaml
from dotenv import set_key
from auth_database_grants import (identifier, grant_blog_excel_snapshots, grant_excel_templates, grant_space_customization, provision, verify,
                                  verify_blog_excel_snapshots, verify_space_customization,
                                  grant_blog_favorites, verify_blog_favorites, grant_account_actions)
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'services/python-agent'))
from app.config import settings
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--refresh-space-grants', action='store_true', help='Update only space customization grants on the owned local Blog account')
parser.add_argument('--refresh-excel-grants', action='store_true', help='Update snapshot and template grants on owned local runtime accounts')
parser.add_argument('--refresh-favorite-grants', action='store_true', help='Update Blog favorites outbox permissions')
parser.add_argument('--refresh-action-grants', action='store_true', help='Enable Blog to record approved account changes')
parser.add_argument('--refresh-video-grants', action='store_true', help='Read only the video workspace projection')
args = parser.parse_args()
refresh = args.refresh_video_grants or args.refresh_space_grants or args.refresh_excel_grants or args.refresh_favorite_grants or args.refresh_action_grants
manifest=ROOT/'temp/auth-database-users.json'
if refresh and not manifest.exists():
    raise SystemExit('Local runtime account manifest is missing.')
if manifest.exists():data=json.loads(manifest.read_text(encoding='utf-8'))
else:
    suffix=secrets.token_hex(4)
    data={'owner':'easyjob-unified-auth','database':settings.MYSQL_DB,'users':{role:{'name':f'ej_{role}_{suffix}','password':secrets.token_urlsafe(32)}for role in ('auth','blog','agent')}}
    manifest.write_text(json.dumps(data),encoding='utf-8')
if data.get('owner')!='easyjob-unified-auth' or data.get('database')!=settings.MYSQL_DB:raise SystemExit('Runtime account manifest ownership mismatch.')
options=dict(host=settings.MYSQL_HOST,port=settings.MYSQL_PORT,database=settings.MYSQL_DB,autocommit=True)
public_key = os.environ.get('MYSQL_SERVER_RSA_PUBLIC_KEY')
if public_key:
    options['server_public_key'] = Path(public_key).read_bytes()
if refresh:
    if settings.MYSQL_HOST not in ('localhost', '127.0.0.1', '::1'):
        raise SystemExit('The local Blog grant refresh requires a loopback MySQL connection.')
    blog = data['users']['blog']
    excel = data['users'].get('excel') if args.refresh_excel_grants else None
    with pymysql.connect(**options, user=settings.MYSQL_USER, password=settings.MYSQL_PASSWORD) as connection:
        if args.refresh_video_grants:
            with connection.cursor() as cursor:
                cursor.execute(f"GRANT SELECT ON {identifier(settings.MYSQL_DB)}.video_workspace TO %s@'localhost'", (blog['name'],))
        if args.refresh_favorite_grants:
            grant_blog_favorites(connection, settings.MYSQL_DB, blog['name'])
        if args.refresh_action_grants:
            grant_account_actions(connection, settings.MYSQL_DB, blog['name'])
        if args.refresh_space_grants:
            grant_space_customization(connection, settings.MYSQL_DB, blog['name'])
        if args.refresh_excel_grants:
            grant_blog_excel_snapshots(connection, settings.MYSQL_DB, blog['name'])
        if excel:
            grant_excel_templates(connection, settings.MYSQL_DB, excel['name'])
    with pymysql.connect(**options, user=blog['name'], password=blog['password']) as connection:
        if args.refresh_video_grants:
            with connection.cursor() as cursor:
                cursor.execute('SELECT id, work_title FROM video_workspace LIMIT 0')
        if args.refresh_action_grants:
            with connection.cursor() as cursor:
                cursor.execute('SELECT run_id, approval_id, body_hash FROM blog_account_action LIMIT 0')
                cursor.execute('INSERT INTO blog_account_action (run_id,user_id,approval_id,body_hash) '
                               'SELECT NULL,NULL,NULL,NULL WHERE FALSE')
        if args.refresh_favorite_grants:
            verify_blog_favorites(connection)
        if args.refresh_space_grants:
            verify_space_customization(connection)
        if args.refresh_excel_grants:
            verify_blog_excel_snapshots(connection)
    if excel:
        with pymysql.connect(**options, user=excel['name'], password=excel['password']) as connection:
            verify(connection, 'excel')
    print('Requested local runtime permissions verified.')
    sys.exit(0)
connection=pymysql.connect(**options,user=settings.MYSQL_USER,password=settings.MYSQL_PASSWORD)
try:
    plugin_tables=provision(connection,settings.MYSQL_DB,data['users'])
finally:connection.close()
for role,account in data['users'].items():
    connection=pymysql.connect(**options,user=account['name'],password=account['password'])
    try:verify(connection,role,settings.MYSQL_DB,plugin_tables=plugin_tables)
    finally:connection.close()
for file,role in [('application-runtime.yml','blog'),('auth-runtime.yml','auth')]:
    path=ROOT/'temp'/file;config=yaml.safe_load(path.read_text(encoding='utf-8'));account=data['users'][role]
    config.setdefault('spring',{}).setdefault('datasource',{}).update(username=account['name'],password=account['password'])
    path.write_text(yaml.safe_dump(config,allow_unicode=True,sort_keys=False),encoding='utf-8')
account=data['users']['agent']
set_key(ROOT/'services/python-agent/.env.runtime.local','AGENT_MYSQL_USER',account['name'])
set_key(ROOT/'services/python-agent/.env.runtime.local','AGENT_MYSQL_PASSWORD',account['password'])
print('Three owned runtime database users provisioned; allowed/forbidden column and table checks passed. Maintenance credentials unchanged.')
