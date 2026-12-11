import base64
from contextlib import contextmanager
from email.message import EmailMessage
import importlib
import json
import smtplib
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException
from pydantic import ValidationError

from app.services import mcp_plugins, plugins
from app.services.plugin_submissions import PluginSubmissions
from app.public_api import PluginReview
from test_mcp_plugin_directory import CatalogDatabase

mail = importlib.import_module('app.services.qq_mail')
CREDS = {'email': 'example@qq.com', 'code': 'abcdefghijklmnop'}


class QQMailTests(IsolatedAsyncioTestCase):
    def test_imap_search_and_read_are_bounded_and_do_not_mark_read(self):
        connection = MagicMock()
        connection.response.return_value = ('UIDVALIDITY', [b'42'])
        message = EmailMessage()
        message['Subject'] = '项目进展'
        message['From'] = 'team@example.org'
        message.set_content('<p>更新项目文档</p><script>hidden()</script>', subtype='html')
        connection.fetch.return_value = ('OK', [(b'120 (UID 81 BODY[HEADER]', message.as_bytes())])
        connection.uid.return_value = ('OK', [(b'120 (UID 81 BODY[]', message.as_bytes())])

        @contextmanager
        def inbox(_):
            yield connection, 120

        with patch.object(mail, 'inbox', inbox):
            found = mail.read_operation(CREDS, mail.SearchMail(query='项目'))
            self.assertEqual('42:81', found['messages'][0]['message_id'])
            self.assertEqual(100, found['scanned'])
            connection.fetch.assert_called_once_with('21:120', '(UID BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)]<0.2048>)')
            result = mail.read_operation(CREDS, mail.ReadMail(message_id='42:81'))
            self.assertEqual('更新项目文档', result['body'])
            connection.uid.assert_called_once_with('FETCH', '81', '(BODY.PEEK[]<0.49152>)')
            with self.assertRaises(HTTPException):
                mail.read_operation(CREDS, mail.ReadMail(message_id='11:81'))

    async def test_send_requires_approval_and_rechecks_account_binding(self):
        grant = {'plugin_id': mail.QQ_MAIL_ID, 'version': '1', 'connection_version': 'original'}
        context = {'user_id': 1, 'plugin_discoveries': [grant], 'run_id': 'test', 'current_task': {
            'tool_args': {'plugin_id': mail.QQ_MAIL_ID, 'tool_name': 'send_mail',
                          'arguments_json': json.dumps({'to': 'team@example.org', 'subject': '项目', 'body': '已更新'})}}}
        approve = AsyncMock(return_value={'status': 'tool_error', 'result': '用户拒绝'})
        with patch.object(mail.qq_mail, 'active', AsyncMock(return_value={'connection_version': 'original'})), \
                patch.object(mail, 'approved_write', approve), patch.object(mail, 'send_operation') as send:
            self.assertEqual('tool_error', (await mail.qq_mail.execute(context))['status'])
            approve.assert_not_awaited()
            context['plugin_approval_node'] = True
            await mail.qq_mail.execute(context)
            self.assertEqual('team@example.org', approve.await_args.kwargs['arguments']['to'])
            self.assertNotIn('code', approve.await_args.kwargs['arguments'])
            send.assert_not_called()
            with patch.object(mcp_plugins, 'builtin_acquired', AsyncMock(return_value=False)):
                refused = await approve.await_args.kwargs['dispatch']()
            self.assertEqual('WRITE_AUTHORIZATION_UNAVAILABLE', refused['tool_failure']['code'])
            send.assert_not_called()
        with self.assertRaises(ValidationError):
            mail.SendMail(to='a@example.com,b@example.com', subject='测试', body='正文')

    async def test_review_and_purchase_are_required_separately(self):
        database = CatalogDatabase()
        self.addCleanup(database.connection.close)
        database.is_connected = True
        submissions = PluginSubmissions(mcp_plugins.McpPluginDirectory(database=database))
        await database.execute("""INSERT INTO agent_plugin_shop_product(plugin_id,name,listed)
                                  VALUES('qq_mail','QQ 邮箱',FALSE)""")
        with patch.object(mcp_plugins, 'db', database):
            self.assertEqual('pending', await submissions.submit_builtin(mail.QQ_MAIL_ID))
            await database.execute("INSERT INTO plugin_shop_order(plugin_id,user_id) VALUES('qq_mail',2)")
            self.assertFalse(await mcp_plugins.builtin_acquired(2, mail.QQ_MAIL_ID))
            await submissions.review(1, mail.QQ_MAIL_ID, PluginReview(decision='approve'))
            self.assertTrue(await mcp_plugins.builtin_acquired(2, mail.QQ_MAIL_ID))
            self.assertFalse(await mcp_plugins.builtin_acquired(3, mail.QQ_MAIL_ID))
            self.assertEqual(1, await database.fetch_val("SELECT listed FROM agent_plugin_shop_product"))

    def test_smtp_uses_tls_and_only_the_approved_recipient(self):
        args = mail.SendMail(to='team@example.org', subject='项目', body='已更新')
        with patch.object(mail.smtplib, 'SMTP_SSL') as transport:
            session = transport.return_value.__enter__.return_value
            self.assertEqual('succeeded', mail.send_operation(CREDS, args)['status'])
            transport.assert_called_once()
            self.assertEqual(('smtp.qq.com', 465), transport.call_args.args)
            session.login.assert_called_once_with(CREDS['email'], CREDS['code'])
            self.assertEqual({'from_addr': CREDS['email'], 'to_addrs': [args.to]},
                             session.send_message.call_args.kwargs)
            self.assertEqual(args.body, session.send_message.call_args.args[0].get_content().strip())
            session.send_message.side_effect = smtplib.SMTPServerDisconnected()
            self.assertEqual('WRITE_RESULT_UNKNOWN', mail.send_operation(CREDS, args)['tool_failure']['code'])

    def test_mail_credentials_cannot_be_opened_by_another_account(self):
        key = base64.b64encode(bytes(32)).decode()
        with patch.object(plugins.settings, 'AGENT_PLUGIN_ACTIVE_KEY', 'test'), \
                patch.object(plugins.settings, 'AGENT_PLUGIN_KEYS_JSON', json.dumps({'test': key})):
            key_id, ciphertext = plugins.seal(1, 'version', CREDS, plugin_id=mail.QQ_MAIL_ID)
            row = {'connection_version': 'version', 'key_id': key_id, 'credentials': ciphertext}
            self.assertNotIn(CREDS['code'].encode(), ciphertext)
            self.assertEqual(CREDS, plugins.unseal(1, row, plugin_id=mail.QQ_MAIL_ID))
            with self.assertRaises(mail.InvalidTag):
                plugins.unseal(2, row, plugin_id=mail.QQ_MAIL_ID)
