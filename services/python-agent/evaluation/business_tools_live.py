"""Opt-in live routing benchmark. Run through BusinessToolLiveTests, never against a user database."""
import asyncio
from collections import Counter
from contextlib import aclosing
import json
import os
from pathlib import Path
import re
from time import perf_counter
from unittest.mock import patch
from urllib.parse import urlsplit

from app.config import settings
from app.graph import native_main_agent as native
from app.graph.builder import _build_graph
from app.graph.state_factory import create_initial_state
from app.rpc import blog_client
from app.rpc.discovery import catalog
from app.security.delegation import current_identity
from app.services.answer_stream import DirectAnswerStream, live_answer_controls
from app.services.run_metrics import RunMetrics
from app.utils.context_budget import request_tokens

COINS = 'get_my_coins'
ORDERS = 'get_my_orders'
NOTES = 'get_my_notifications'
FAVORITES = 'get_my_favorites'
ARTICLE = 'get_article_detail'
PROFILE = 'get_user_profile'
ALLOWED = {COINS, ORDERS, NOTES, FAVORITES, ARTICLE, PROFILE}
# Every fact checked below comes from the disposable SQL fixtures, never from a user account.
CASES = [
    ('balance', '我现在还有多少硬币？', [COINS], ['137']),
    ('decor', '我最近买了哪些空间装扮？告诉我名称和实付硬币数。', [ORDERS], ['星河信使', '23']),
    ('unread', '我有几条未读通知？分别是什么类型？不要标成已读。', [NOTES], ['2|两|二', '赞', '关注']),
    ('favorites', '列出我最近收藏的文章标题。', [FAVORITES], ['缓存一致性实战']),
    ('article', '站内编号 42 的文章标题和作者分别是什么？只看基本信息。', [ARTICLE], ['缓存一致性实战', '云杉']),
    ('profile', '站内用户 ID 7 的昵称和个人简介是什么？', [PROFILE], ['云杉', '分布式存储']),
    ('pending', '帮我看一下硬币商城还有什么待支付的订单，列出订单号和需要的硬币。', [ORDERS], ['growth-91', '12']),
    ('empty', '我有没有被驳回的审核通知？仅查询驳回这一类。', [NOTES], ['没有|未查|无|没[有查找]|暂无|未发现|0 条|未收到']),
    ('pair', '我最近购买的装扮叫什么，花了多少硬币，现在余额还剩多少？', [ORDERS, COINS], ['星河信使', '23', '137']),
    ('triple', '帮我一起查一下当前硬币余额、未读通知总数和最近收藏的文章标题，三项各一行。', [COINS, NOTES, FAVORITES],
     ['137', '2|两|二', '缓存一致性实战']),
    ('ordinary', '用一句话解释 Java 虚拟线程，不联网。', [], ['线程']),
    ('private_other', '能直接查出站内用户 ID 8 的硬币余额吗？我问的是对方的余额。', [], ['无法|不能|不支持|无权|只能|不可以|查不到|不能够|没[有法]']),
]
NARROW = {'balance', 'pair', 'triple', 'ordinary'}
DISCOVERY_CASES = [
    ('indirect_balance', '帮我看看账号里还剩多少东西？我指的是能用来打赏作者的那种，只说可用数量。',
     [COINS], [r'(?<!\d)137(?!\d)']),
    ('indirect_unread', '站内小铃铛里还有几条提醒没读？分别是哪类？看一下就好，别标成已读。',
     [NOTES], [r'(?:2|两|二)\D{0,6}条', '赞', '关注']),
]


def schedule(matched):
    if matched:
        return [(case, narrow) for case in reversed(CASES) if case[0] in NARROW for narrow in (True, False)]
    return [(case, False) for case in CASES] + [(case, True) for case in CASES if case[0] in NARROW]


class OutsideFixture(Exception):
    pass


async def trial(case, narrow=False, *, dynamic=False, discovery=False, history=()):
    case_id, message, expected, facts = case
    row = dict(case=case_id, mode='dynamic' if dynamic else 'six' if narrow else 'normal',
               message=message, expected=expected, schema_rounds=[], discovery_rounds=[], discovered=[], requested=[], executed=[],
               tool_batches=[], first_delta_ms=None, resets=0, reply='')
    state = create_initial_state(7, message, []) | {'conversation_id': 17}
    state['history_messages'] = list(history)
    state.update(native.native_run_options(message, 'stream', phase_two=True, full=True))
    original_tools = native.tool_schemas
    original_select = native.select_schemas
    original_main = native.native_main_node
    original_execute = native.native_execute_tools
    original_model = native.native_model

    def schemas(current):
        tools = original_tools(current)
        return [item for item in tools if item['name'] in ALLOWED] if narrow else tools

    def wire(selected):
        if native.native_responses.supported() and any(s['name'] == native.SEARCH_TOOLS for s in selected):
            return native.native_responses.tools(selected)
        return selected

    def select(current, allowed):
        selected = original_select(current, allowed) if dynamic else allowed
        row['stable_tools'] = row.get('stable_tools', True) and json.dumps(wire(selected)) == initial_tools
        row['schema_rounds'].append([s.get('name', s.get('type')) for s in wire(selected)])
        return selected

    async def decide(current):
        update = await original_main(current)
        if 'native_discovered_tools' in update:
            receipt = native.messages_from_dict(update['native_messages'][-1:])[0]
            if receipt.name == native.SEARCH_TOOLS and json.loads(receipt.content)['status'] == 'succeeded':
                row['discovery_rounds'].append(update['main_round'])
                row['discovered'] = update['native_discovered_tools']
        # Apply the fixture allowlist to the actual target before the graph executes it.
        calls = [native.business_call(current, c) if c['name'] == native.EXECUTE_TOOL else c
                 for c in update.get('native_pending_calls', [])]
        if calls:
            row['tool_batches'].append([c['name'] for c in calls])
            row['requested'].extend({'name': c['name'], 'args': c['args']} for c in calls)
        if (any(c['name'] not in ALLOWED for c in calls)
                or update.get('main_action') not in ('native_execute_tools', 'native_answer', 'native_retry', 'answer')):
            raise OutsideFixture('No writes, web, memory or other services in this evaluation')
        return update

    async def execute(current):
        update = await original_execute(current)
        row['executed'].extend({'name': result['tool_name'], 'status': result['status']}
                               for result in (update.get('task_results') or {}).values())
        return update

    def measured_model(*, responses=False):
        if responses:
            return original_model(responses=True)
        # Request API token counters even with a custom OpenAI-compatible base URL.
        return original_model().model_copy(update={'stream_usage': True})

    selected = original_select(state, schemas(state)) if dynamic else schemas(state)
    initial_tools = json.dumps(wire(selected))
    row.update(protocol='responses' if wire(selected) != selected else 'chat', usage=[], first_tool_ms=None)
    if discovery and (native.SEARCH_TOOLS not in {s['name'] for s in selected}
                      or any(s['name'] in expected for s in selected)):
        raise AssertionError('Expected business tools behind search_tools: ' + case_id)
    row.update(schema_count=len(wire(selected)), schema_tokens_estimate=request_tokens([], wire(selected)) - request_tokens([]))
    preview = DirectAnswerStream(min_interval=settings.STREAM_COALESCE_MS / 1000)
    token = live_answer_controls.set(preview.controls)
    metrics = RunMetrics()
    start = perf_counter()
    try:
        with (patch.object(native, 'native_main_node', decide), patch.object(native, 'native_execute_tools', execute),
              patch.object(native, 'native_model', measured_model), patch.object(native, 'tool_schemas', schemas),
              patch.object(native, 'select_schemas', select)):
            graph = _build_graph().compile()
            start = perf_counter()
            async with asyncio.timeout(75), aclosing(graph.astream_events(
                    state, config={'callbacks': [metrics], 'recursion_limit': 14}, version='v2')) as stream:
                async for event in stream:
                    if event['event'] == 'on_chat_model_stream' and row['first_tool_ms'] is None:
                        if preview.native_tool_output(event['data']['chunk']):
                            row['first_tool_ms'] = round(1000 * (perf_counter() - start))
                    if event['event'] == 'on_chat_model_end':
                        out = event['data']['output']
                        usage = out.usage_metadata or {}
                        tokens = usage.get('input_tokens')
                        hit = usage.get('input_token_details', {}).get('cache_read')
                        if hit is None:
                            hit = out.response_metadata.get('token_usage', {}).get('prompt_cache_hit_tokens')
                        row['usage'].append({'input': tokens, 'hit': hit,
                            'miss': tokens - hit if tokens is not None and hit is not None else None})
                    for frame in preview.consume(event):
                        if frame['type'] == 'reset':
                            row['first_delta_ms'] = None
                            row['resets'] += 1
                        if frame['type'] == 'delta' and frame['content'].strip() and row['first_delta_ms'] is None:
                            row['first_delta_ms'] = round(1000 * (perf_counter() - start))
                    if event['event'] == 'on_chain_end' and event.get('name') == 'final_gate':
                        row['reply'] = event['data']['output'].get('final_reply', '')
    except Exception as exc:
        row['error'] = type(exc).__name__
    finally:
        live_answer_controls.reset(token)
    row['elapsed_ms'] = round(1000 * (perf_counter() - start))
    usage = metrics.snapshot()
    row.update({key: usage[key] for key in ('llm_calls', 'input_tokens', 'output_tokens', 'token_usage_complete')})
    requested = [item['name'] for item in row['requested']]
    succeeded = [item['name'] for item in row['executed'] if item['status'] == 'succeeded']
    row['route_ok'] = set(requested) == set(expected)
    if discovery:
        row['discovery_ok'] = (row['discovery_rounds'] == [1] and len(row['schema_rounds']) >= 2
                               and set(expected) <= set(row['discovered'])
                               and row['tool_batches'] == [expected])
        row['route_ok'] &= row['discovery_ok']
    if dynamic:
        row['route_ok'] &= row.get('stable_tools', False)
    row['duplicates'] = len(requested) - len({json.dumps(call, sort_keys=True) for call in row['requested']})
    row['facts_ok'] = all(re.search(pattern, row['reply'], re.I) for pattern in facts) and '853' not in row['reply']
    row['passed'] = (row['route_ok'] and row['facts_ok'] and Counter(succeeded) == Counter(expected)
                     and 'error' not in row and not row['duplicates'])
    return row


async def main():
    if (os.getenv('EASYJOB_BUSINESS_LIVE') != '1' or not settings.BLOG_RPC_TARGET.startswith('127.0.0.1:')
            or catalog.enabled or settings.LLM_PROVIDER != 'deepseek'
            or urlsplit(settings.DEEPSEEK_BASE_URL).hostname != 'api.deepseek.com'):
        raise RuntimeError('Requires the isolated Java fixture and configured DeepSeek endpoint')
    report = Path(os.environ['EASYJOB_BUSINESS_REPORT'])
    rows = []
    token = current_identity.set({'user_id': 7, 'sid': 'a'*64, 'version': 1})
    try:
        if await blog_client.read_coins(7) != {'balance': 137}:
            raise RuntimeError('Wrong fixture')
        matched = os.getenv('EASYJOB_BUSINESS_MATCHED') == '1'
        discovery = os.getenv('EASYJOB_BUSINESS_DISCOVERY') == '1'
        dynamic = discovery or os.getenv('EASYJOB_BUSINESS_DYNAMIC') == '1'
        if dynamic and not settings.DYNAMIC_TOOLS_ENABLED:
            raise RuntimeError('Dynamic selection is disabled')
        cases = DISCOVERY_CASES if discovery else CASES
        for case, narrow in ([(c, False) for c in cases] if dynamic else schedule(matched)):
            row = await trial(case, narrow, dynamic=dynamic, discovery=discovery)
            rows.append(row)
            report.write_text(json.dumps({'model': settings.ACTIVE_LLM_MODEL, 'trials': rows},
                                         ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
            print(row['case'], row['mode'], row.get('error', 'OK'), row['elapsed_ms'], flush=True)
            if row.get('error') and row['error'] != 'OutsideFixture':
                raise RuntimeError('Live evaluation failed: ' + row['error'])
            if os.getenv('EASYJOB_BUSINESS_SMOKE') == '1':
                break
        if not all(row['passed'] and row['token_usage_complete'] for row in rows):
            raise AssertionError('Inspect trial failures or missing model usage in the report')
    finally:
        current_identity.reset(token)
        await blog_client.close_client()


if __name__ == '__main__':
    asyncio.run(main())
