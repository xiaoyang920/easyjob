from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from unittest import TestCase
from unittest.mock import MagicMock

from pymysql.err import OperationalError


spec = spec_from_file_location('plugin_grants_under_test',
    Path(__file__).resolve().parents[3] / 'scripts' / 'auth_database_grants.py')
grants = module_from_spec(spec)
spec.loader.exec_module(grants)


class PluginDatabaseGrantTests(TestCase):
    def setup_database(self):
        connection = MagicMock()
        return connection, connection.cursor.return_value.__enter__.return_value

    def test_provision_grants_plugin_tables_only_to_agent_and_returns_probe_scope(self):
        connection, cursor = self.setup_database()
        cursor.fetchall.side_effect = [
            [(table,) for table in (*grants.PLUGIN_TABLES, 'article_info')],
            [('user_id',), ('password',), ('role',), ('status',), ('nick_name',)],
        ]
        accounts = {role: {'name': f'ej_{role}_fixture', 'password': 'fixture'}
                    for role in ('auth', 'blog', 'agent', 'excel', 'index')}
        self.assertEqual(grants.PLUGIN_TABLES, grants.provision(connection, 'easyjob', accounts))
        for table in grants.PLUGIN_TABLES:
            statements = [call.args[0] for call in cursor.execute.call_args_list
                          if f'ON `easyjob`.`{table}`' in call.args[0]]
            self.assertEqual([f"GRANT SELECT,INSERT,UPDATE,DELETE ON `easyjob`.`{table}` TO 'ej_agent_fixture'@'localhost'"],
                             statements)

    def test_verify_checks_agent_access_and_rejects_accidental_blog_permissions(self):
        def run_verify(role, *, accidentally_allowed=False):
            connection, cursor = self.setup_database()

            def execute(sql):
                if any(f'`{table}`' in sql for table in grants.PLUGIN_TABLES):
                    if role == 'agent' or (accidentally_allowed and 'SELECT credentials ' in sql):
                        return
                    raise OperationalError(1142, 'table access denied')
                if sql in ('SELECT password FROM user_info LIMIT 0', 'UPDATE user_info SET password=password WHERE 1=0',
                           'UPDATE user_info SET auth_version=auth_version WHERE 1=0',
                           'SELECT event_id FROM auth_outbox LIMIT 0',
                           'UPDATE agent_schema_migration SET version=version WHERE 1=0',
                           'SELECT report_version FROM excel_template_version LIMIT 0',
                           'UPDATE article_info SET title=title WHERE 1=0'):
                    raise OperationalError(1142, 'table access denied')

            cursor.execute.side_effect = execute
            grants.verify(connection, role, 'easyjob', plugin_tables=grants.PLUGIN_TABLES)
            return [call.args[0] for call in cursor.execute.call_args_list]

        for role in ('agent', 'blog'):
            statements = run_verify(role)
            for table in grants.PLUGIN_TABLES:
                key = {'agent_mcp_plugin_submitter': 'owner_id', 'agent_skill_activation': 'skill_id',
                       'agent_feishu_oauth_client': 'callback_hash'}.get(table, 'plugin_id')
                self.assertIn(f'SELECT {key} FROM `easyjob`.`{table}` LIMIT 0', statements)
                self.assertIn(f'UPDATE `easyjob`.`{table}` SET {key}={key} WHERE 1=0', statements)
            self.assertIn('SELECT credentials FROM `easyjob`.`agent_plugin_connection` LIMIT 0', statements)
            self.assertIn('UPDATE `easyjob`.`agent_plugin_connection` SET credentials=NULL WHERE 1=0', statements)
        with self.assertRaisesRegex(RuntimeError, 'blog passed a forbidden'):
            run_verify('blog', accidentally_allowed=True)
