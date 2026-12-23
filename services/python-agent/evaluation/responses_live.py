"""Opt-in, paired DeepSeek benchmark. Only synthetic account data leaves the process."""
import asyncio
import json
import os
from unittest.mock import AsyncMock, patch

from app.config import settings, use_llm_provider
from app.graph.native_responses import supported
from app.rpc import blog_client
from app.security.delegation import current_identity
from evaluation import business_tools_live as bench

CASES = [
    ('balance', '查询我的可用硬币余额，只回答数字。', [bench.COINS], ['137']),
    ('orders', '再看一下最近的订单，告诉我装扮名称和实付硬币数。', [bench.ORDERS], ['星河信使', '23']),
    ('unread', '还有多少条未读通知？请查询最新数量。', [bench.NOTES], ['2|两|二']),
]


async def compare():
    if os.getenv('EASYJOB_RESPONSES_LIVE') != '1' or not supported() or not settings.DYNAMIC_TOOLS_ENABLED:
        raise RuntimeError('Requires explicit opt-in and official DeepSeek Flash with native tool search')
    orders = {'items': [{'orderId': 'dec-01', 'name': '星河信使', 'state': 'PAID',
                         'coinCost': 23, 'category': 'decoration'}], 'has_more': False}
    notes = {'items': [{'notificationType': 1}, {'notificationType': 2}], 'total_unread': 2, 'has_more': False}
    with (patch.object(bench, 'ALLOWED', {bench.COINS, bench.ORDERS, bench.NOTES}),
          patch.multiple(settings, PRIVATE_TOOLS_ENABLED=True, COINS_ENABLED=True, ORDERS_ENABLED=True,
                         NOTIFICATIONS_ENABLED=True, TOOL_CACHE_ENABLED=False),
          patch.object(blog_client, 'read_coins', AsyncMock(return_value={'balance': 137})),
          patch.object(blog_client, 'list_orders', AsyncMock(return_value=orders)),
          patch.object(blog_client, 'list_notifications', AsyncMock(return_value=notes))):
        for group in range(4):
            histories = {True: [], False: []}
            for turn, (name, question, expected, facts) in enumerate(CASES, 1):
                for flag in ([True, False] if (group + turn) % 2 else [False, True]):
                    msg = f'【模拟会话 {group + 1}】' + question
                    with patch.object(settings, 'DEEPSEEK_RESPONSES_ENABLED', flag):
                        row = await bench.trial((name, msg, expected, facts), dynamic=True, history=histories[flag])
                    histories[flag].extend([dict(role='user', content=msg), dict(role='assistant', content=row['reply'])])
                    report = {k: v for k, v in row.items() if k not in ('schema_rounds', 'requested', 'message', 'reply')}
                    print(json.dumps(dict(report, group=group + 1, turn=turn), ensure_ascii=False), flush=True)
                    if row.get('error') not in (None, 'OutsideFixture'):
                        raise RuntimeError(row['error'])


if __name__ == '__main__':
    token = current_identity.set({'user_id': 7, 'sid': 'a'*64, 'version': 1})
    try:
        with use_llm_provider('deepseek'):
            asyncio.run(compare())
    finally:
        current_identity.reset(token)
