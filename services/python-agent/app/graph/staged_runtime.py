"""Shared dependency, fencing and citation guards; isolated read-only Subagents."""
import asyncio
import json
import re
import time
import inspect
import hashlib

from langgraph.config import get_config
from langgraph.errors import GraphInterrupt

from app.graph.staged_plan import ExecutionTask, load_execution_task
from app.graph.nodes.search_worker import search_worker_node
from app.graph.nodes.analysis_worker import analysis_worker_node
from app.services.run_repository import run_repository
from app.services.article_delivery import article_links
from app.services.evidence_verifier import verify_public_evidence
from app.services.agent_events import activity, node_activity
from app.security.capabilities import task_capabilities
from app.config import settings
from app.utils.context_budget import ContextBudgetExceeded, input_budget
from app.utils.token_utils import count_tokens
from app.models.memory_overlay import turn_memory_context
from app.services.browser_control import BROWSER_TOOLS
from app.services.tracing import traced
from app.tools.public_queries import (BUSINESS_TOOLS, GUARDED_QUERIES, PRIVATE_QUERY_TOOLS,
                                      PUBLIC_QUERY_TOOLS, WEB_QUERY_TOOLS, run_only_web_result)


def result_view(state, task_id, result):
    """Normalize legacy result metadata without replacing immutable outcomes."""
    actor = result.get("actor")
    if actor is None:
        action = next((entry["action"] for entry in state.get("action_history", [])
                       if task_id in entry.get("task_ids", [])), "delegate")
        actor = "subagent" if action == "delegate" else "main"
    kind = result.get("kind", result.get("subagent"))
    return {**{k: v for k, v in result.items() if k != "subagent"}, "kind": kind, "actor": actor,
            "retrieval_target": result.get("retrieval_target", "knowledge" if kind == "search" else None)}


def task_context(state, task):
    turn_context = turn_memory_context(state)
    task = ExecutionTask.model_validate(task)
    results = state.get("task_results") or {}
    dependencies = {}
    for dep in task.depends_on:
        result = results.get(dep)
        if not result or result["status"] != "succeeded":
            raise ValueError("必需依赖缺失或未成功")
        dependencies[dep] = result_view(state, dep, result)
    assessment = (state.get('main_decision') or {}).get('evidence_assessment')
    if assessment is not None and task.actor == 'main' and task.kind in ('analysis', 'writing'):
        # Main-authored artifacts/drafts inherit only its chosen sources. Do not
        # mutate stored results or pre-judge new sources inside a delegated DAG.
        selected = set(assessment['selected_ids'])
        for dep, result in list(dependencies.items()):
            citations = [c for c in result.get('citations', []) if str(c['id']) in selected]
            articles = {str(c.get('articleId')) for c in citations if c.get('articleId')}
            filtered = {**result, 'citations': citations, 'article_cards': [
                card for card in result.get('article_cards', []) if str(card['articleId']) in articles]}
            if result.get('retrieval_report', {}).get('assessment_owner') == 'main':
                contents = result.get('citation_contents', {})
                filtered['result'] = '\n\n'.join(
                    f"[{c['id']}] {c.get('title', '')}\n{contents.get(str(c['id']), c.get('excerpt', ''))}" for c in citations)
            dependencies[dep] = filtered
    for result in dependencies.values():
        # Internal source storage must not duplicate full chunks in model inputs.
        result.pop('citation_contents', None)
        if task.kind == 'writing' and result.get('citations'):
            # Readback task IDs can differ from the original evidence namespace.
            # Annotate only the worker projection, after source selection.
            result['citation_markers'] = [f"[{c['id']}]" for c in result['citations']]
    target_draft = {}
    if task.draft_source_task_id:
        source = dependencies.get(task.draft_source_task_id, {})
        document = source.get('draft_document')
        if source.get('retrieval_target') != 'drafts' or not document or not document.get('editable'):
            raise ValueError("必须先读取可编辑的本人草稿全文")
        target_draft = dict(document)
    evidence = {}
    for result in dependencies.values():
        for citation in result.get("citations", []):
            cid = str(citation["id"])
            if cid in evidence and evidence[cid] != citation:
                raise ValueError("依赖引用编号存在冲突证据")
            evidence[cid] = citation
    if task.requires_evidence and task.kind in ("analysis", "writing") and not evidence:
        raise ValueError("必需证据缺失")
    if task.kind == 'writing' and state.get('draft_mode') in ('verbatim', 'polish'):
        if target_draft or dependencies:
            raise ValueError('原文转稿只接受本会话的上一条回答')
        evidence = {str(c['id']): c for c in state['draft_source']['citations']}
    from app.services.grounding import source_contents
    evidence_contents = {str(source['id']): source['content'] for source in source_contents(state, list(evidence.values()))}
    context = {
        "user_id": state["user_id"], "run_id": state.get("run_id", ""),
        "execution_token": state.get("execution_token", ""),
        "conversation_id": state.get("conversation_id"),
        "browser_session_id": state.get("browser_session_id"),
        "origin_article_id": state.get("origin_article_id"),
        "article_context": state.get("article_context", {}),
        "editor_context": state.get('editor_context', {}) if task.retrieval_target == 'editor' else {},
        "known_page_urls": [c['url'] for result in results.values() if result.get('status') == 'succeeded'
                            for c in result.get('citations', []) if c.get('url')] if task.urls else [],
        "task_id": task.task_id, "current_task": task.model_dump(),
        "user_message": task.instruction, "task_descriptions": {task.kind: task.instruction},
        "request_goal": state["user_message"] if task.actor == "main" else task.instruction,
        "required_skills": task.required_skills, "history_messages": [], "memory_context": "",
        "user_profile": turn_context['user_profile'] if task.actor == "main" else {},
        "active_constraints": [c for c in turn_context['active_constraints'] if c["id"] not in state.get("constraint_overrides", [])],
        "dependency_context": dependency_text(dependencies),
        "target_draft": target_draft,
        "citations": list(evidence.values()), "evidence_contents": evidence_contents, "allow_web": task.allow_web,
        "dependency_cards": [card for dep in dependencies.values() for card in dep.get("article_cards", [])],
        "execution_mode": "delegate" if task.actor == "subagent" else "direct",
        "private_context": task.tool_name in BROWSER_TOOLS or task.tool_name in PRIVATE_QUERY_TOOLS or task.tool_name == 'call_plugin_tool' or
            task.retrieval_target in ('memory', 'drafts', 'editor') or
            any(r.get('private_context') or r.get('tool_name') in PRIVATE_QUERY_TOOLS
                or r.get('retrieval_target') in ('memory', 'drafts', 'editor')
                for r in dependencies.values()),
        "capabilities": sorted(task_capabilities(task, state)),
        "restricted_capabilities": state.get('restricted_capabilities', []),
        "cancelled": False, "reflection_feedback": "", "worker_results": [],
    }
    if task.tool_name in WEB_QUERY_TOOLS or any(run_only_web_result(dep) for dep in dependencies.values()):
        context['run_only_web'] = True
    if task.tool_name in GUARDED_QUERIES or any(dep.get('live_query') for dep in dependencies.values()):
        context['live_query'] = True
    if state.get('draft_mode') == 'rewrite' and task.retrieval_target == 'knowledge':
        context['refresh_requested'] = True
    if task.kind == 'writing':
        if mode := state.get('draft_mode'):
            context['draft_mode'] = mode
            if mode in ('verbatim', 'polish'):
                context['draft_source'] = state['draft_source']
                context['private_context'] = True
        # Only scheduling metadata enters lookup_known_tasks. The private reply
        # above is a writing input, never a public result or a retrieval source.
        context.update(main_round=state.get('main_round', 0),
            correction_count=state.get('correction_count', 0),
            action_history=state.get('action_history', []), observations=state.get('observations', []),
            lookup_known_tasks={tid: {key: value for key, value in result.items()
                if key in ('status', 'source_context', 'previous_run_id')}
                for tid, result in results.items()})
    return context


def dependency_text(dependencies):
    text = json.dumps(dependencies, ensure_ascii=False)
    if len(text) > settings.DEPENDENCY_MAX_CHARS or count_tokens(text) > input_budget(settings.WORKER_OUTPUT_MAX_TOKENS):
        raise ContextBudgetExceeded("依赖资料超出当前任务上下文预算，请收窄任务")
    return text


REFERENCE = re.compile(r"\[((?:[a-z][a-z0-9_]*:)?(?:web)?\d+)\](?!\()")


def invalid_references(text, citations):
    text = re.sub(r"```.*?```|`[^`]*`", "", text, flags=re.DOTALL)
    allowed = {str(c["id"]) for c in citations}
    return set(REFERENCE.findall(text)) - allowed


def used_evidence(text, citations, cards):
    """Allowed evidence is not automatically a source used in the answer."""
    visible_text = re.sub(r"```.*?```|`[^`]*`", "", text, flags=re.DOTALL)
    referenced = set(REFERENCE.findall(visible_text))
    _, linked = article_links(text, citations)
    selected = [c for c in citations if str(c["id"]) in referenced]
    # A direct link without a badge still needs a source on replay.
    linked.difference_update(str(c.get("articleId")) for c in selected)
    for source in citations:
        aid = str(source.get('articleId'))
        if aid in linked:
            selected.append(source)
            linked.remove(aid)
    article_ids = {str(c.get("articleId")) for c in selected if c.get("articleId")}
    return selected, [card for card in cards if str(card["articleId"]) in article_ids]


def within_result_budget(text, *, raw):
    tokens = input_budget(settings.WORKER_OUTPUT_MAX_TOKENS) if raw else settings.WORKER_OUTPUT_MAX_TOKENS
    return len(text) <= settings.TASK_RESULT_MAX_CHARS and count_tokens(text) <= tokens


def task_result(state, update, *, raw_retrieval=False):
    actor = "subagent" if state.get("execution_mode") == "delegate" else "main"
    task = load_execution_task(state["current_task"], actor)
    if raw_retrieval and not (task.kind == "search" and task.actor == "main" and task.retrieval_target == "knowledge"):
        raise PermissionError("只有主代理的原始知识检索可以标记资料正文")
    workers = update.get("worker_results") or []
    if len(workers) != 1 or not (workers[0].get("result") or "").strip():
        raise ValueError("执行任务没有唯一有效结果")
    citations = update.get("citations", state.get("citations", []))
    cards = update.get("article_cards", state.get("dependency_cards", []))
    memory_lookup = task.retrieval_target == "memory"
    private_lookup = task.retrieval_target in ("memory", "drafts", "editor")
    if private_lookup and (citations or cards):
        raise ValueError("私有检索结果不能携带公共文章引用或卡片")
    result = workers[0]
    # Raw data can be projected to an index. Generated prose stays within the worker allowance.
    public_query = task.kind == 'tool' and task.tool_name in PUBLIC_QUERY_TOOLS
    if not within_result_budget(result['result'], raw=task.kind == 'search' or public_query):
        if task.tool_name in BUSINESS_TOOLS:
            from app.services.tool_recovery import ToolTaskError
            raise ToolTaskError('QUERY_RESULT_TOO_LARGE', '查询结果超过存储预算，请缩小查询范围或分页读取。', tool=task.tool_name)
        raise ValueError("执行任务输出超出预算")
    status = result.get("status", "succeeded")
    if status in ("success", "degraded"):
        status = "succeeded"
    # Stored historical text may contain old reference markers; it is data,
    # not a freshly generated answer with public article evidence.
    # Original documents can quote footnotes and old chat references. They are
    # data, not newly authored citations; generated outputs still use this gate.
    plugin_sources = task.tool_name == 'call_plugin_tool' and not cards and all(
        c.get('sourceType') == 'github' and not c.get('articleId') for c in citations)
    if task.kind == 'tool' and task.tool_name not in ('read_task_result', 'read_task_results') and (citations or cards) and not plugin_sources:
        raise ValueError('普通工具资料不能自行授予正文引用或文章卡片')
    if status == "succeeded" and task.kind != 'tool' and not private_lookup and not raw_retrieval and invalid_references(result["result"], citations):
        status = "invalid_citation"
    if status == "succeeded" and task.requires_evidence and not citations:
        status = "insufficient_evidence"
    cache = update.get('tool_cache') or (update.get('retrieval_report') or {}).get('web', {}).get('cache')
    return {"task_id": task.task_id, "kind": task.kind, "actor": task.actor, "status": status,
            **({'tool_cache': cache, 'source_run_updated_at': cache['observed_at']} if cache else {}),
            **({'run_only_web': True} if state.get('run_only_web') else {}),
            **({'live_query': True} if state.get('live_query') else {}),
            'private_context': task.tool_name in PRIVATE_QUERY_TOOLS or bool(state.get('private_context')),
            "retrieval_target": task.retrieval_target, "result": result["result"], "citations": citations,
            "article_cards": cards,
            **({'result_reads': update['result_reads'], 'tool_name': task.tool_name} if 'result_reads' in update else {}),
            **({'result_access_metrics': update['result_access_metrics']} if 'result_access_metrics' in update else {}),
            **({'evidence_scope': update['evidence_scope']} if 'evidence_scope' in update else {}),
            **({k: update[k] for k in ('editor_snapshot_id', 'editor_part') if k in update} if task.retrieval_target == 'editor' else {}),
            **({'draft_document': update['draft_document']} if task.retrieval_target == 'drafts' and update.get('draft_document') else {}),
            **({"retrieval_report": update["retrieval_report"]} if update.get("retrieval_report") else {}),
            **({'citation_contents': {str(c['id']): update['citation_contents'][str(c['id'])]
                                     for c in citations if str(c['id']) in update['citation_contents']}}
               if raw_retrieval and update.get('citation_contents') else {}),
            **({"memory_sources": update.get("memory_sources", []), "memory_found": update["memory_found"],
                "memory_match_count": update["memory_match_count"]} if memory_lookup else {}),
            "draft_article_id": update.get("draft_article_id"),
            **({'grounding_audit': update['grounding_audit']} if update.get('grounding_audit') else {}),
            "draft_title": result.get("draft_title", ""),
            "instruction": task.instruction}


async def assert_run(state):
    if state.get("run_id"):
        await run_repository.assert_executor(state["run_id"], executor_token(state))


def executor_token(state):
    # Resume uses the existing checkpoint and a newly claimed executor token.
    # Run configuration is issued by RunService, never model-generated state.
    try:
        return get_config()["configurable"].get("execution_token") or state.get("execution_token")
    except RuntimeError:
        return state.get("execution_token")


def guard_node(name, function):
    async def execute(state):
        await assert_run(state)
        # Checkpoints contain the previous generation's token. Every node-local
        # side effect (including memory enqueue) must use the newly claimed one.
        if state.get('run_id') or executor_token(state):
            state = {**state, 'execution_token': executor_token(state)}
        run_id = state.get("run_id")
        started = time.perf_counter()
        round_number = state.get("main_round", 0) + (name == "main_agent")
        label = f"{state['task_id']}.{name}" if state.get("task_id") else f"round_{round_number}.{name}"
        if run_id:
            await run_repository.event(run_id, label, "started")
            if hasattr(run_repository, 'mark_recovery_node'):
                await run_repository.mark_recovery_node(run_id, executor_token(state), name)
        await node_activity(state, name, "active")
        try:
            output = function(state)
            if inspect.isawaitable(output):
                output = await output
            from app.services.run_metrics import metrics_from
            metrics = metrics_from(get_config())
            if run_id and metrics and hasattr(run_repository, 'persist_metrics'):
                await run_repository.persist_metrics(run_id, executor_token(state), metrics)
            if run_id:
                new_results = (output or {}).get('task_results') or {}
                if new_results and hasattr(run_repository, 'record_public_sources'):
                    await run_repository.record_public_sources(run_id, executor_token(state), new_results)
                if hasattr(run_repository, 'record_progress'):
                    from app.services.run_history import progress_snapshot
                    merged = {**state, **(output or {}), 'task_results': {
                        **(state.get('task_results') or {}), **((output or {}).get('task_results') or {})}}
                    await run_repository.record_progress(run_id, executor_token(state), progress_snapshot(merged, name, 'succeeded'))
                await run_repository.event(run_id, label, "succeeded", int((time.perf_counter()-started)*1000))
            status = "error" if name == "native_answer_node" and output.get("backend_boundary") else "done"
            await node_activity(state, name, status)
            return output
        except GraphInterrupt:
            if run_id:
                await run_repository.event(run_id, label, "interrupted", int((time.perf_counter()-started)*1000))
            await node_activity(state, name, "paused")
            raise
        except BaseException as error:
            from app.services.run_metrics import metrics_from
            metrics = metrics_from(get_config())
            if run_id and metrics and hasattr(run_repository, 'persist_metrics'):
                await run_repository.persist_metrics(run_id, executor_token(state), metrics)
            if run_id:
                from app.services.grounding import DraftVerificationError
                if isinstance(error, DraftVerificationError):
                    await run_repository.record_delivery_failure(run_id, executor_token(state), error.audit, str(error))
                if hasattr(run_repository, 'record_progress'):
                    from app.services.run_history import progress_snapshot
                    failed_state = {**state, 'grounding_audit': error.audit} if isinstance(error, DraftVerificationError) else state
                    await run_repository.record_progress(run_id, executor_token(state), progress_snapshot(failed_state, name, 'failed'))
                await run_repository.event(run_id, label, "failed", int((time.perf_counter()-started)*1000))
            await node_activity(state, name, "error")
            raise

    async def guarded(state):
        attributes = {'easyjob.run.id': str(state['run_id'])} if state.get('run_id') else {}
        with traced(f'agent.stage.{name}', attributes=attributes, paused_on=(GraphInterrupt,)):
            return await execute(state)

    return guarded


async def subagent_node(state):
    await assert_run(state)
    started = time.perf_counter()
    task = load_execution_task(state["current_task"], "subagent")
    if state.get("execution_mode") != "delegate" or task.kind not in ("search", "analysis"):
        raise PermissionError("子代理执行入口仅接受受控只读委派任务")
    runners = {"search": search_worker_node, "analysis": analysis_worker_node}
    if state.get("run_id"):
        await run_repository.event(state["run_id"], task.task_id, "started")
    await activity(state, "task", {"search": "检索资料", "analysis": "分析资料"}[task.kind])
    try:
        update = await asyncio.wait_for(runners[task.kind](state), 120)
        result = task_result(state, update)
        # A citation formatting fault does not justify another retrieval call.
        if result["status"] == "invalid_citation" and task.kind != "search":
            await activity(state, "citation_correction", "修正引用格式")
            retry_state = {**state, "reflection_feedback": "只使用已提供的引用编号，删除无法匹配证据的引用。"}
            update = await asyncio.wait_for(runners[task.kind](retry_state), 60)
            result = task_result(state, update)
            await activity(state, "citation_correction", "修正引用格式",
                           "done" if result["status"] == "succeeded" else "error")
        await assert_run(state)
        if state.get("run_id"):
            await run_repository.event(state["run_id"], task.task_id, result["status"], int((time.perf_counter()-started)*1000))
        await activity(state, "task", {"search": "检索资料", "analysis": "分析资料"}[task.kind],
                       "done" if result["status"] == "succeeded" else "error")
        return {"task_results": {task.task_id: result}}
    except BaseException:
        if state.get("run_id"):
            await run_repository.event(state["run_id"], task.task_id, "failed", int((time.perf_counter()-started)*1000))
        await activity(state, "task", "执行子任务", "error")
        raise


async def final_gate(state, *, review_chat=False):
    await assert_run(state)
    text = state.get("final_reply", "")
    if not text.strip():
        raise ValueError("汇总没有有效回复")
    evidence = state.get('delivery_evidence') or {}
    from app.graph.delivery_recovery import can_lookup, supplemented_evidence
    state, evidence = supplemented_evidence(state, evidence)
    citations = evidence.get('citations', state.get('citations') or [])
    if not state.get('draft_article_id'):
        text, _ = article_links(text, citations)
    if invalid_references(text, citations):
        raise ValueError("最终回复包含不存在的引用")
    from app.services.grounding import AUDIT_VERSION, verify_delivery, EvidenceLookupNeeded
    edits = state.get('editor_edits') or []
    # Old in-flight checkpoints can finish a review they already started.
    resume_review = (state.get('delivery_review') or {}).get('phase') in ('retrieving', 'repairing')
    if state.get('backend_boundary'):
        from app.graph.main_agent import valid_backend_boundary
        if not valid_backend_boundary(state, text, citations):
            raise ValueError('边界回复与后端状态不一致')
        audit = {'version': AUDIT_VERSION, 'status': 'not_required', 'review_calls': 0,
                 'repair_calls': 0, 'reason_code': 'backend_boundary',
                 'text_hash': hashlib.sha256(text.encode()).hexdigest()}
    elif (review_chat or resume_review) and not state.get('browser_session_id'):
        await verify_public_evidence(citations)
        try:
            text, audit = await verify_delivery(state, text, citations, allow_retrieval=can_lookup(state))
        except EvidenceLookupNeeded as gap:
            return {'grounding_audit': gap.audit, 'delivery_review': {
                'phase': 'needs_retrieval', 'candidate_hash': hashlib.sha256(text.encode()).hexdigest(),
                'issues': gap.issues, 'audit': gap.audit, 'lookup_count': 0,
                'review_projection': gap.review_projection},
                'observations': [*state.get('observations', []), {
                    'round': state.get('main_round', 0), 'action': 'answer',
                    'status': 'needs_evidence', 'findings': gap.audit.get('initial_findings', [])}]}
    else:
        from app.services.execution_facts import delivery_notices, execution_facts, execution_issues
        if execution_issues(text, execution_facts(state)):
            raise ValueError('回复中的执行状态与后端记录不一致')
        notes = [note for note in delivery_notices({**state, 'grounding_audit': {}}, citations) if note not in text]
        if notes:
            text += '\n\n' + '\n'.join(notes)
        audit = {'version': AUDIT_VERSION, 'status': 'not_required', 'review_calls': 0,
                 'repair_calls': 0, 'reason_code': 'programmatic_checks'}
    if invalid_references(text, citations):
        raise ValueError('依据修正包含不存在的引用')
    if edits:
        if not (review_chat or resume_review):
            await verify_public_evidence(citations)
        # Review the actual proposed replacement, not just the surrounding reply.
        for edit in edits:
            replacement = edit['after']
            reviewed, edit_audit = await verify_delivery(state, replacement, citations, allow_retrieval=False)
            if reviewed != replacement or edit_audit.get('status') not in ('verified', 'not_required'):
                edits = []
                text += '\n\n修改建议未通过内容核验，请调整要求后重试。'
                break
        else:
            await assert_run(state)
            edits = [{**edit, 'citations': citations} for edit in edits]
    await verify_public_evidence(citations)
    # A semantic repair may itself have introduced a URL.
    if not state.get('draft_article_id') and (review_chat or resume_review):
        text, _ = article_links(text, citations)
    audit['text_hash'] = hashlib.sha256(text.encode()).hexdigest()
    return {'final_reply': text, 'grounding_audit': audit, 'delivery_evidence': evidence, 'editor_edits': edits,
            'delivery_review': {'phase': 'complete', 'lookup_count': audit.get('lookup_count', 0)}}
