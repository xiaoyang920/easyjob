"""Shared runtime grants. Only supplied accounts are changed; no secrets logged."""
import re
import pymysql

PLUGIN_TABLES = ('agent_plugin_connection', 'agent_mcp_plugin', 'agent_mcp_plugin_user',
                 'agent_mcp_plugin_submission', 'agent_mcp_plugin_submitter', 'agent_skill_activation',
                 'agent_feishu_oauth_client')


def identifier(value):
    if not re.fullmatch(r'[a-zA-Z0-9_]+', value):
        raise ValueError('Unexpected SQL identifier')
    return '`' + value + '`'


def grant_space_customization(connection, database, blog_user):
    """Add just the space feature grants to an existing local Blog account."""
    if not re.fullmatch(r'ej_blog_[a-z0-9_]{1,16}', blog_user):
        raise ValueError('Unexpected local Blog runtime account')
    schema = identifier(database)
    user = f"'{blog_user}'@'localhost'"
    columns = 'space_banner_url, space_banner_position, space_banner_view'
    with connection.cursor() as cursor:
        cursor.execute(f'GRANT SELECT ({columns}), UPDATE ({columns}) ON {schema}.user_info TO {user}')
        cursor.execute(f'GRANT SELECT, INSERT, UPDATE (name, coin_price, sort_order, listed, version) ON {schema}.space_skin TO {user}')
        cursor.execute(f'GRANT SELECT, INSERT ON {schema}.user_space_skin TO {user}')
        for table in ('space_artwork', 'space_product_artwork'):
            cursor.execute(f'GRANT SELECT, INSERT ON {schema}.{table} TO {user}')
        cursor.execute(f'GRANT UPDATE (name, artist, version, withdrawn) ON {schema}.space_artwork TO {user}')
        cursor.execute(f'GRANT SELECT, INSERT, DELETE ON {schema}.user_equipped_artwork TO {user}')
        cursor.execute(f'GRANT SELECT, INSERT, UPDATE, DELETE ON {schema}.space_banner_review TO {user}')


def verify_space_customization(connection):
    with connection.cursor() as cursor:
        cursor.execute('SELECT space_banner_url, space_banner_position, space_banner_view FROM user_info LIMIT 0')
        cursor.execute('SELECT skin_id, name, coin_price, listed, sort_order, version FROM space_skin LIMIT 0')
        cursor.execute('SELECT skin_id FROM user_space_skin LIMIT 0')
        cursor.execute('SELECT artwork_id, artist, withdrawn, version, assets, settings FROM space_artwork LIMIT 0')
        cursor.execute('UPDATE space_artwork SET version=version WHERE 1=0')
        cursor.execute('SELECT artwork_id FROM space_product_artwork LIMIT 0')
        cursor.execute('SELECT artwork_id FROM user_equipped_artwork LIMIT 0')
        cursor.execute('SELECT review_id, view_json FROM space_banner_review LIMIT 0')
        cursor.execute('UPDATE space_skin SET version = version WHERE 1 = 0')


def grant_account_actions(connection, database, blog_user):
    if not re.fullmatch(r'ej_blog_[a-z0-9_]{1,16}', blog_user):
        raise ValueError('Unexpected local Blog runtime account')
    with connection.cursor() as cursor:
        cursor.execute(f"GRANT SELECT, INSERT ON {identifier(database)}.blog_account_action TO '{blog_user}'@'localhost'")


def grant_blog_favorites(connection, database, blog_user):
    if not re.fullmatch(r'ej_blog_[a-z0-9_]{1,16}', blog_user):
        raise ValueError('Unexpected local Blog runtime account')
    with connection.cursor() as cursor:
        cursor.execute(f"GRANT SELECT, INSERT, UPDATE ON {identifier(database)}.favorite_cache_outbox "
                       f"TO '{blog_user}'@'localhost'")


def verify_blog_favorites(connection):
    with connection.cursor() as cursor:
        cursor.execute('SELECT user_id, revision, available_at FROM favorite_cache_outbox LIMIT 0')
        cursor.execute('UPDATE favorite_cache_outbox SET available_at=NULL WHERE 1=0')


def grant_blog_excel_snapshots(connection, database, blog_user):
    if not re.fullmatch(r'ej_blog_[a-z0-9_]{1,16}', blog_user):
        raise ValueError('Unexpected local Blog runtime account')
    with connection.cursor() as cursor:
        cursor.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {identifier(database)}.blog_excel_report_snapshot "
                       f"TO '{blog_user}'@'localhost'")


def verify_blog_excel_snapshots(connection):
    with connection.cursor() as cursor:
        cursor.execute('SELECT job_no FROM blog_excel_report_snapshot LIMIT 0')
        cursor.execute('UPDATE blog_excel_report_snapshot SET captured_at=captured_at WHERE 1=0')


def grant_excel_templates(connection, database, excel_user, host='localhost'):
    if not re.fullmatch(r'ej_excel_[a-z0-9_]{1,16}', excel_user) or host not in ('localhost', '%'):
        raise ValueError('Unexpected Excel runtime account')
    schema = identifier(database)
    account = f"'{excel_user}'@'{host}'"
    with connection.cursor() as cursor:
        cursor.execute(f'GRANT SELECT,UPDATE (active_version) ON {schema}.excel_template_head TO {account}')
        cursor.execute(f'GRANT SELECT,INSERT ON {schema}.excel_template_version TO {account}')


def grant_media(connection, database, name, host='localhost'):
    if not re.fullmatch(r'ej_media_[a-z0-9_]{1,16}', name) or host not in ('localhost', '%'):
        raise ValueError('Unexpected media account')
    with connection.cursor() as cursor:
        cursor.execute(f"GRANT SELECT,INSERT,UPDATE ON {identifier(database)}.media_owner TO '{name}'@'{host}'")
        cursor.execute(f"GRANT SELECT,INSERT,UPDATE,DELETE ON {identifier(database)}.media_item TO '{name}'@'{host}'")


def provision(connection, database, accounts, host='localhost'):
    roles = set(accounts)
    if not {'auth', 'blog', 'agent'} <= roles <= {'auth', 'blog', 'agent', 'excel', 'index', 'media'} or host not in ('localhost', '%'):
        raise ValueError('Unexpected runtime account scope')
    schema_name = database
    database = identifier(schema_name)
    with connection.cursor() as cursor:
        cursor.execute('SHOW TABLES')
        tables = [row[0] for row in cursor.fetchall()]
        cursor.execute('SHOW COLUMNS FROM user_info')
        columns = [row[0] for row in cursor.fetchall()]
        auth_owned = {'email', 'password', 'role', 'status', 'auth_version', 'last_login_time', 'last_login_ip'}
        profile = [name for name in columns if name not in auth_owned and name != 'user_id']
        readable = [name for name in columns if name != 'password']
        agent_owned = {name for name in tables if name.startswith(('agent_', 'ai_', 'direct_chat_'))
                       or name in ('user_memory', 'user_memory_change', 'user_profile', 'maintenance_cursor')}
        agent_owned.discard('agent_schema_migration')
        for role, account in accounts.items():
            if not re.fullmatch(r'ej_' + role + r'_[a-z0-9_]{1,16}', account['name']):
                raise ValueError('Unexpected runtime account name')
            user = "'" + account['name'] + "'@'" + host + "'"
            credentials = (account['name'], host, account['password'])
            cursor.execute('CREATE USER IF NOT EXISTS %s@%s IDENTIFIED BY %s', credentials)
            cursor.execute('ALTER USER %s@%s IDENTIFIED BY %s', credentials)
            cursor.execute('REVOKE ALL PRIVILEGES, GRANT OPTION FROM ' + user)
            if role == 'media':
                grant_media(connection, schema_name, account['name'], host)
                continue
            if role == 'index':
                # Advisory locks need a connection but no schema or table grants.
                continue
            if role == 'excel':
                cursor.execute(f'GRANT SELECT,INSERT,UPDATE ON {database}.excel_export_job TO {user}')
                grant_excel_templates(connection, schema_name, account['name'], host)
                continue
            if role == 'auth':
                cursor.execute(f'GRANT SELECT, INSERT ON {database}.user_info TO {user}')
                cursor.execute(f'GRANT UPDATE ({",".join(map(identifier, sorted(auth_owned)))}) ON {database}.user_info TO {user}')
                for table in ('auth_audit', 'auth_outbox'):
                    cursor.execute(f'GRANT SELECT,INSERT,UPDATE,DELETE ON {database}.{identifier(table)} TO {user}')
                continue
            cursor.execute(f'GRANT SELECT ({",".join(map(identifier, readable))}) ON {database}.user_info TO {user}')
            if role == 'blog':
                cursor.execute(f'GRANT UPDATE ({",".join(map(identifier, profile))}) ON {database}.user_info TO {user}')
            for table in tables:
                if table == 'feed_public_video':
                    if role == 'blog':
                        cursor.execute(f'GRANT SELECT ON {database}.feed_public_video TO {user}')
                    continue
                if table == 'video_recommendation_feedback':
                    if role == 'blog':
                        cursor.execute(f'GRANT SELECT,INSERT,UPDATE,DELETE ON {database}.video_recommendation_feedback TO {user}')
                    continue
                if table == 'video_interaction_source':
                    if role == 'blog':
                        cursor.execute(f'GRANT SELECT ON {database}.video_interaction_source TO {user}')
                    continue
                if table in ('video_post', 'video_post_like', 'video_post_report'):
                    if role == 'blog':
                        cursor.execute(f'GRANT SELECT,INSERT,UPDATE ON {database}.{identifier(table)} TO {user}')
                    continue
                if table == 'video_workspace':
                    if role == 'blog':
                        cursor.execute(f'GRANT SELECT ON {database}.video_workspace TO {user}')
                    continue
                if table in ('media_owner', 'media_item'):
                    continue
                if table in ('user_info', 'excel_export_job', 'excel_template_head', 'excel_template_version') or table.startswith('auth_'):
                    continue
                if table in PLUGIN_TABLES and role != 'agent':
                    continue
                if table == 'agent_plugin_shop_product' and role == 'blog':
                    cursor.execute(f'GRANT SELECT ON {database}.{identifier(table)} TO {user}')
                    continue
                if table == 'blog_account_action':
                    if role == 'blog':
                        cursor.execute(f'GRANT SELECT,INSERT ON {database}.blog_account_action TO {user}')
                    continue
                if table == 'favorite_cache_outbox':
                    if role == 'blog':
                        cursor.execute(f'GRANT SELECT,INSERT,UPDATE ON {database}.favorite_cache_outbox TO {user}')
                    continue
                if table in ('space_banner_review', 'blog_excel_report_snapshot') and role != 'blog':
                    continue
                writable = (role == 'blog' and table != 'agent_schema_migration') or table in agent_owned
                privileges = 'SELECT,INSERT,UPDATE,DELETE' if writable else 'SELECT'
                cursor.execute(f'GRANT {privileges} ON {database}.{identifier(table)} TO {user}')
    return tuple(table for table in PLUGIN_TABLES if table in tables)


def verify(connection, role, database=None, *, plugin_tables=()):
    """Empty reads and no-op writes exercise grants without changing any rows."""
    with connection.cursor() as probe:
        def denied(sql):
            try:
                probe.execute(sql)
            except pymysql.err.OperationalError as error:
                if error.args[0] not in (1142, 1143):
                    raise
            else:
                raise RuntimeError(f'{role} passed a forbidden database operation')

        for table in plugin_tables:
            target = (f'{identifier(database)}.' if database else '') + identifier(table)
            check = probe.execute if role == 'agent' else denied
            key = {'agent_mcp_plugin_submitter': 'owner_id', 'agent_skill_activation': 'skill_id',
                   'agent_feishu_oauth_client': 'callback_hash'}.get(table, 'plugin_id')
            check(f'SELECT {key} FROM {target} LIMIT 0')
            check(f'UPDATE {target} SET {key}={key} WHERE 1=0')
            if table == 'agent_plugin_connection':
                check(f'SELECT credentials FROM {target} LIMIT 0')
                check(f'UPDATE {target} SET credentials=NULL WHERE 1=0')

        if role == 'media':
            probe.execute('SELECT owner_id FROM media_owner LIMIT 0')
            probe.execute('UPDATE media_item SET status=status WHERE 1=0')
            denied('SELECT user_id FROM user_info LIMIT 0')
            return
        if role == 'index':
            probe.execute("SELECT GET_LOCK('easyjob_index_grant_probe', 0)")
            if probe.fetchone()[0] != 1:
                raise RuntimeError('Index role could not acquire an advisory lock')
            probe.execute("SELECT RELEASE_LOCK('easyjob_index_grant_probe')")
            if probe.fetchone()[0] != 1:
                raise RuntimeError('Index role could not release an advisory lock')
            denied(f'SELECT article_id FROM {identifier(database)}.article_info LIMIT 0')
            return
        if role == 'excel':
            probe.execute('SELECT job_no FROM excel_export_job LIMIT 0')
            probe.execute('UPDATE excel_export_job SET status=status WHERE 1=0')
            probe.execute('SELECT report_version FROM excel_template_version LIMIT 0')
            probe.execute('UPDATE excel_template_head SET active_version=active_version WHERE 1=0')
            denied('DELETE FROM excel_export_job WHERE 1=0')
            denied('UPDATE excel_template_version SET file_name=file_name WHERE 1=0')
            denied('SELECT user_id FROM user_info LIMIT 0')
            return
        probe.execute('SELECT user_id FROM user_info LIMIT 0')
        if role == 'auth':
            probe.execute('SELECT password FROM user_info LIMIT 0')
            probe.execute('UPDATE user_info SET auth_version=auth_version WHERE 1=0')
            probe.execute('SELECT event_id FROM auth_outbox LIMIT 0')
            denied('UPDATE user_info SET nick_name=nick_name WHERE 1=0')
            denied('SELECT article_id FROM article_info LIMIT 0')
        else:
            denied('SELECT password FROM user_info LIMIT 0')
            denied('UPDATE user_info SET password=password WHERE 1=0')
            denied('UPDATE user_info SET auth_version=auth_version WHERE 1=0')
            denied('SELECT event_id FROM auth_outbox LIMIT 0')
            denied('UPDATE agent_schema_migration SET version=version WHERE 1=0')
            denied('SELECT report_version FROM excel_template_version LIMIT 0')
            probe.execute('SELECT article_id FROM article_info LIMIT 0')
            if role == 'blog':
                probe.execute('UPDATE user_info SET nick_name=nick_name WHERE 1=0')
            else:
                denied('UPDATE article_info SET title=title WHERE 1=0')
