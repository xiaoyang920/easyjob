"""Compare the Agent's structured, native direct and native streaming paths over HTTP."""
import argparse
import asyncio
import json
import math
import os
from pathlib import Path
from time import perf_counter
from uuid import uuid4

import httpx


PROVIDERS = ('deepseek', 'gemini')
STRATEGIES = ('structured', 'direct', 'stream')
SMOKE_CASES = [
    {'id': 'etag', 'group': 'plain', 'message': '用一句话解释 HTTP ETag。'},
    {'id': 'site', 'group': 'retrieval', 'message': '本轮只查站内。请搜索 Spring Boot 入门教程，给出找到的资料或说明未找到。'},
]


def response_data(response):
    response.raise_for_status()
    payload = response.json()
    if payload['code'] != 200:
        raise ValueError(f"EasyJob code={payload['code']}")
    return payload['data']


async def trial(client, case, provider, strategy):
    request = {'message': case['message'], 'modelProvider': provider, 'requestId': str(uuid4())}
    if strategy != 'structured':
        request['nativeAnswerStrategy'] = strategy
    row = {'case': case['id'], 'group': case['group'], 'provider': provider, 'strategy': strategy,
           'first_answer_ms': None, 'settled_ms': None, 'answer_resets': 0, 'success': False}
    start = perf_counter()
    try:
        async with client.stream('POST', '/api/agent/chat/stream', json=request) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line.startswith('data:'):
                    continue
                frame = line[5:].strip()
                elapsed = round((perf_counter() - start) * 1000)
                if frame.startswith('__RUN_ID__:'):
                    row['run_id'] = frame.partition(':')[2]
                elif frame.startswith('__ANSWER__:'):
                    delta = json.loads(frame.partition(':')[2])
                    if delta.get('type') == 'reset':
                        row['answer_resets'] += 1
                        row['first_answer_ms'] = None
                    elif (row['first_answer_ms'] is None and delta.get('type') == 'delta'
                          and delta.get('content', '').strip()):
                        row['first_answer_ms'] = elapsed
                elif frame.startswith('__REPLY__:'):
                    row['settled_ms'] = elapsed
                    if row['first_answer_ms'] is None:
                        row['first_answer_ms'] = elapsed
                elif frame.startswith('[ERROR]'):
                    row['error'] = 'agent_stream_error'
        if rid := row.get('run_id'):
            data = response_data(await client.get(f'/api/agent/runs/{rid}'))
            result = data.get('result') or {}
            metrics = result.get('metrics') or {}
            row.update(status=data['status'], delivery_status=result.get('delivery_status'),
                       actual_mode=result.get('main_loop_mode', 'structured'),
                       actual_strategy=result.get('native_answer_strategy'),
                       llm_calls=metrics.get('llm_calls'), input_tokens=metrics.get('input_tokens'),
                       output_tokens=metrics.get('output_tokens'),
                       grounding=(result.get('grounding_audit') or {}).get('status'),
                       citations=len(result.get('citations') or []))
            row['success'] = (row['status'] == 'succeeded' and row['delivery_status'] != 'incomplete'
                              and row['settled_ms'] is not None and 'error' not in row
                              and (row['actual_strategy'] or row['actual_mode']) == strategy)
    except (httpx.HTTPError, ValueError) as error:
        row['error'] = (f'http_{error.response.status_code}' if isinstance(error, httpx.HTTPStatusError)
                        else type(error).__name__)
    return row


def summarize(rows):
    groups = {}
    for row in rows:
        groups.setdefault((row['provider'], row['strategy'], row['group']), []).append(row)

    def quantile(rows, key, percentile):
        values = sorted(row[key] for row in rows if row.get(key) is not None)
        return values[math.ceil(len(values) * percentile) - 1] if values else None

    summary = []
    for (provider, strategy, group), trials in groups.items():
        succeeded = [row for row in trials if row['success']]
        summary.append({'provider': provider, 'strategy': strategy, 'group': group,
                        'attempted': len(trials), 'succeeded': len(succeeded),
                        'trials_with_answer_reset': sum(row['answer_resets'] > 0 for row in trials),
                        'first_answer_p50_ms': quantile(succeeded, 'first_answer_ms', .5),
                        'first_answer_p95_ms': quantile(succeeded, 'first_answer_ms', .95),
                        'settled_p50_ms': quantile(succeeded, 'settled_ms', .5),
                        'llm_calls_p50': quantile(succeeded, 'llm_calls', .5),
                        'input_tokens_p50': quantile(succeeded, 'input_tokens', .5),
                        'output_tokens_p50': quantile(succeeded, 'output_tokens', .5)})
    return summary


async def compare(token, cases, base_url, repeats, strategies=('direct', 'stream')):
    rows = []
    async with httpx.AsyncClient(base_url=base_url, trust_env=False, timeout=210,
                                 headers={'Authorization': f'Bearer {token}'}) as client:
        for _ in range(repeats):
            for provider in PROVIDERS:
                for case in cases:
                    for strategy in strategies:
                        row = await trial(client, case, provider, strategy)
                        print(json.dumps(row, ensure_ascii=False), flush=True)
                        rows.append(row)
    return {'trials': rows, 'summary': summarize(rows)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-url', default='http://127.0.0.1:8088')
    parser.add_argument('--cases', type=Path, help='JSON array of cases with id, group and message')
    parser.add_argument('--repeats', type=int, default=1)
    parser.add_argument('--strategies', nargs='+', choices=STRATEGIES, default=['direct', 'stream'],
                        help='Use structured with a server that routes unspecified requests to the legacy loop.')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error('--repeats must be positive')
    if not (token := os.environ.get('EASYJOB_EVAL_ACCESS_TOKEN')):
        parser.error('EASYJOB_EVAL_ACCESS_TOKEN is required')
    cases = json.loads(args.cases.read_text(encoding='utf-8')) if args.cases else SMOKE_CASES
    report = asyncio.run(compare(token, cases, args.base_url, args.repeats, args.strategies))
    if args.output:
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report['summary'], ensure_ascii=False))


if __name__ == '__main__':
    main()
