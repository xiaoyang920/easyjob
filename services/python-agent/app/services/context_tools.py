"""Scoped readers. Tool arguments cannot choose user, conversation or run identity."""
import json
from time import perf_counter
from app.services.evidence_verifier import verify_public_evidence
from app.security.capabilities import require_capability
from app.tools.public_queries import run_only_web_result


def result(text, citations=None):
    return {'status': 'succeeded', 'result': text, 'citations': citations or [], 'article_cards': []}


def validate_result_requests(context, sources):
    require_capability(context, 'platform_read')
    args = context['current_task']['tool_args']
    from app.services.result_access import resolve_source
    requests = args.get('requests') or [args]
    def validate(task_id, source):
        _validate_result(context, source)
    return [(request, *resolve_source(sources, request['source_task_id'], validate))
            for request in requests]


def validate_result_access(context, sources):
    return validate_result_requests(context, sources)[0][2]


def _validate_result(context, source):
    from app.services.run_history import readable_result
    if not source or not readable_result(source):
        raise ValueError('只能读取当前运行或本会话目录里的公共只读任务结果，私有资料使用专用工具')
    citations = source.get('citations') or []
    if (run_only_web_result(source) or any(c.get('url') and not c.get('articleId') for c in citations)
            or source.get('tool_name') in ('web_search', 'read_webpage')):
        require_capability(context, 'web_search')
    if any(c.get('articleId') and not c.get('sourceHash') for c in citations):
        raise ValueError('来源缺少版本信息，请重新读取原资料')


async def read_task_result(context):
    from app.services.result_access import read_selection
    from app.services.result_locator import locate
    started = perf_counter()
    selections = validate_result_requests(context, context.get('readable_task_results') or {})
    # Even an unmatched selection includes source metadata. Scope the entire batch.
    run_only_web = any(run_only_web_result(source) for _, _, source in selections)
    # Check every source before returning any part of a batch. A good item must
    # not mask a forbidden source or a source that changed after retrieval.
    all_citations = {}
    for _, _, source in selections:
        for c in source.get('citations') or []:
            if str(c['id']) in all_citations and all_citations[str(c['id'])] != c:
                raise ValueError('引用编号对应的来源存在冲突')
            all_citations[str(c['id'])] = c
    await verify_public_evidence(list(all_citations.values()))
    authorized = perf_counter()
    from app.utils.token_utils import count_tokens
    from app.config import settings
    plans = [locate(task_id, source, args) for args, task_id, source in selections]
    def shares(demands, budget):
        allocated = [0] * len(demands)
        pending = {i for i, demand in enumerate(demands) if demand > 0}
        while pending and budget:
            portion = max(1, budget // len(pending))
            for index in sorted(pending):
                amount = min(portion, demands[index] - allocated[index], budget)
                allocated[index] += amount; budget -= amount
            pending = {i for i in pending if allocated[i] < demands[i]}
        return allocated
    char_shares = shares([plan.demand for plan in plans], 24000)
    token_budget = max(128, settings.WORKER_OUTPUT_MAX_TOKENS // 2)
    token_demands = []
    for index, plan in enumerate(plans):
        preview, _, _ = read_selection(plan.task_id, plan.source, plan.args,
            max_chars=char_shares[index], max_tokens=token_budget, selection=plan)
        fragments = preview.get('fragments', [preview] if 'content' in preview else [])
        token_demands.append(sum(count_tokens(f['content']) for f in fragments))
    batch = context['current_task']['tool_name'] == 'read_task_results'
    for _ in range(4):
        token_shares = shares(token_demands, token_budget)
        payloads, reads, citations, inherited = [], [], {}, {}
        for index, (args, task_id, source) in enumerate(selections):
            payload, spans, selected = read_selection(task_id, source, args,
                max_chars=char_shares[index], max_tokens=max(1, token_shares[index]), selection=plans[index])
            payloads.append(payload); reads.extend(spans)
            for c in selected:
                if spans:
                    cid = str(c['id'])
                    citations[cid] = c
                    if source.get('kind') == 'analysis':
                        origin = (source.get('evidence_scope') or {}).get(cid, {'full': True})
                        existing = inherited.get(cid, {})
                        if origin.get('full') or existing.get('full'):
                            inherited[cid] = {'full': True}
                        else:
                            inherited[cid] = {'reads': [*(existing.get('reads') or []), *(origin.get('reads') or [])]}
        payload = {'results': payloads} if batch else payloads[0]
        output = {**result(json.dumps(payload, ensure_ascii=False), list(citations.values())), 'result_reads': reads}
        if run_only_web:
            output['run_only_web'] = True
        if any(source.get('live_query') for _, _, source in selections):
            output['live_query'] = True
        if not reads:
            output['status'] = 'insufficient_evidence'
        if inherited:
            output['evidence_scope'] = inherited
        size = count_tokens(json.dumps(output, ensure_ascii=False))
        if size <= settings.WORKER_OUTPUT_MAX_TOKENS:
            output['result_access_metrics'] = {'authorization_ms': round((authorized-started)*1000, 2),
                'lookup_ms': round((perf_counter()-authorized)*1000, 2), 'source_count': len(plans),
                'read_chars': sum(r['end_char']-r['start_char'] for r in reads), 'output_tokens': size}
            return output
        token_budget = max(0, token_budget - (size - settings.WORKER_OUTPUT_MAX_TOKENS) - 128)
        if not token_budget:
            break
    raise ValueError('读取结果元数据超过输出预算，请减少批量来源或缩小读取范围')


async def read_task_results(context):
    return await read_task_result(context)
