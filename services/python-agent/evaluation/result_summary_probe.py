"""Opt-in paid DeepSeek A/B/C probe. Synthetic data only, no live tool execution."""
import argparse
import asyncio
from datetime import datetime
import hashlib
import json
from time import perf_counter
from unittest.mock import AsyncMock, patch

import httpx
from langchain_core.messages import AIMessage, message_to_dict
from langchain_core.utils.function_calling import convert_to_openai_tool
from langchain_openai.chat_models.base import _convert_message_to_dict

from app.config import settings, use_llm_provider
from app.graph import native_main_agent as native
from app.graph.state_factory import create_initial_state
from app.services import context_tools, result_summary
from app.services.citation_builder import CitationBuilder
from app.services.public_sources import source_entry

TOPICS = '支付 库存 结算 报表 登录 通知 搜索 订单 发票 退款'.split()


def fixture(n):
    topic = TOPICS[n % 10]
    index, sources, versions = {}, {}, []
    target = f'{7100+n}'
    for i in range(4):
        name = TOPICS[(n+i) % 10]
        text = f'{name}模块的验收口令为{target if not i else 5100+n+i}。'
        docs = [dict(article_id=100+n*4+i, title='项目交接记录', chunk_index=0,
                     section_path=[name if n < 10 else '交接事项'], content=text,
                     source_hash=hashlib.sha256(text.encode()).hexdigest())]
        refs, content = CitationBuilder().build(docs, f'native_{(i+n)%4+1}_0:')
        versions.append(dict(article_id=refs[0].articleId, source_hash=refs[0].sourceHash))
        source = dict(kind='search', actor='main', status='succeeded', retrieval_target='knowledge',
                      result=content, citations=[refs[0].to_dict()], citation_contents={refs[0].id: text})
        entry = source_entry(f'task_{i}', source, datetime(2026, 1, 1))
        directory = json.loads(entry['directory'])
        tid = directory['task_id']
        index[tid] = directory | dict(directory_key=entry['key'], previous_run_id='old')
        sources[tid] = source | dict(task_id=tid, previous_run_id='old')
    prompt = f'根据之前查到的站内项目交接记录，{topic}模块的验收口令是多少？请简短回答并标明依据。'
    if n >= 20:
        prompt = f'把这句话改得简短些，保留数字：{topic}模块本周安排了{target}次验收。'
    return prompt, dict(sorted(index.items())), sources, versions, target


async def trial(client, n, arm):
    prompt, index, sources, versions, target = fixture(n)
    state = create_initial_state(1, prompt, []) | native.native_run_options(prompt, 'stream', full=True, phase_two=True)
    state.update(conversation_id=n+1, public_source_index=index, execution_token='probe')
    row = dict(case=n, arm=arm, hit=0, miss=0, rounds=0, reads=0, irrelevant=0,
               first_hit=False, correct=False, first_text_ms=None)
    start = perf_counter()
    async def load(cid, uid, directories):
        return {tid: sources[tid] for tid in directories}
    with patch.object(settings, 'CONTEXT_RESULT_SUMMARY_MODE', arm), \
            patch.object(result_summary, 'public_read', AsyncMock(return_value=versions)), \
            patch.object(native.public_sources, 'load', load), \
            patch.object(context_tools, 'verify_public_evidence', AsyncMock()):
        for step in range(4):
            schemas = native.tool_schemas(state)
            messages, view, updates, _ = await native.model_request(state, schemas)
            state.update(updates)
            if arm == 'hint':
                # Diagnostic only: isolate the effect of directing the model to citation_id.
                runtime = next(m for m in messages if m.name == 'easyjob_runtime')
                payload = json.loads(runtime.content)
                payload['directory_read_hint'] = result_summary.READ_HINT
                runtime.content = json.dumps(payload, ensure_ascii=False, separators=(',', ':'))
            body = dict(model=settings.DEEPSEEK_MODEL, messages=list(map(_convert_message_to_dict, messages)),
                        tools=list(map(convert_to_openai_tool, schemas)), temperature=0, max_tokens=768,
                        thinking={'type': 'disabled'}, stream=True, stream_options={'include_usage': True})
            calls, text, first = {}, '', None
            async with client.stream('POST', 'https://api.deepseek.com/chat/completions', json=body) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if not line.startswith('data: ') or line == 'data: [DONE]':
                        continue
                    data = json.loads(line[6:])
                    if data.get('usage'):
                        for key in ('hit', 'miss'):
                            row[key] += data['usage'][f'prompt_cache_{key}_tokens']
                    for choice in data.get('choices', []):
                        delta = choice['delta']
                        if delta.get('content'):
                            first = first or round(1000*(perf_counter()-start))
                            text += delta['content']
                        for chunk in delta.get('tool_calls') or []:
                            call = calls.setdefault(chunk['index'], dict(id='', name='', args=''))
                            call['id'] = chunk.get('id') or call['id']
                            fn = chunk.get('function') or {}
                            call['name'] = fn.get('name') or call['name']
                            call['args'] += fn.get('arguments') or ''
            if not calls:
                row['first_text_ms'] = first
                delivered, _ = native.delivery(state, text, view)
                row['correct'] = bool(delivered and target in text and (n >= 20 or
                    any(target in c['excerpt'] and f"[{c['id']}]" in text
                        for c in native.evidence_for(state, view)[1])))
                break
            row['rounds'] += 1
            if any(c['name'] not in native.RESULT_READS for c in calls.values()):
                row['other_tool'] = True
                break
            try:
                parsed = [c | {'args': json.loads(c['args'])} for c in calls.values()]
            except json.JSONDecodeError:
                row['invalid_args'] = True
                break
            row['reads'] += sum(len(c['args'].get('requests', [None])) for c in parsed)
            state.update(main_round=step+1, native_pending_calls=parsed,
                         native_messages=state.get('native_messages', []) + [message_to_dict(AIMessage(content=text, tool_calls=parsed))])
            update = await native.native_execute_tools(state)
            matched = False
            for result in update['task_results'].values():
                if result.get('result_reads'):
                    body = json.loads(result['result'])
                    matched |= any(target in fragment.get('content', '')
                                   for item in body.get('results', [body])
                                   for fragment in item.get('fragments', [item]))
            row.setdefault('batch_hits', []).append(matched)
            row['irrelevant'] += int(not matched or n >= 20)
            if step == 0:
                row['first_hit'] = matched and n < 20
            update['task_results'] = (state.get('task_results') or {}) | update['task_results']
            state.update(update)
    return row


async def run(start=0, stride=1, hint_only=False):
    headers = {'Authorization': f'Bearer {settings.DEEPSEEK_API_KEY}'}
    arms = ['hint'] if hint_only else ['off', 'path', 'summary']
    with use_llm_provider('deepseek'), patch.object(settings, 'CONTEXT_RESULT_SUMMARY_ENABLED', True):
        async with httpx.AsyncClient(timeout=45, headers=headers) as client:
            for n in range(start, 30, stride):
                for k in range(len(arms)):
                    arm = arms[(n+k) % len(arms)]
                    print(json.dumps(await trial(client, n, arm)), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--hint-only', action='store_true')
    parser.add_argument('--shard', type=int, default=0)
    parser.add_argument('--shards', type=int, default=1)
    args = parser.parse_args()
    if not 0 <= args.shard < args.shards:
        parser.error('expected 0 <= shard < shards')
    asyncio.run(run(args.shard, args.shards, args.hint_only))
