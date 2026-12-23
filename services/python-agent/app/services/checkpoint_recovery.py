"""Conservative replay policy for pending graph work, never a write/approval retry."""
from app.graph.staged_plan import load_execution_plan
from app.services.evidence_verifier import verify_public_evidence
from app.services.tool_registry import tool_registry
from datetime import datetime, timedelta, timezone
from app.services.run_history import instant
from app.tools.public_queries import BUSINESS_TOOLS, run_only_web_result


async def validate_snapshot(snapshot, run, repository):
    pending = tuple(snapshot.next)
    state = snapshot.values
    native = state.get('main_loop_mode') == 'native_tools'
    native_nodes = ('native_main_node', 'native_execute_tools', 'native_answer_node')
    allowed = (*native_nodes, 'execute_tool') if native else ('main_agent', 'execute_tool', 'main_retrieve', 'main_delegate')
    if len(pending) != 1 or pending[0] not in allowed:
        return False
    if native and state.get('native_answer_strategy') not in ('direct', 'stream'):
        return False
    if any(state.get(key) for key in ('cancelled', 'business_complete', 'draft_article_id', 'native_browser_handoff',
            'native_browser_task', 'native_browser_summary', 'native_workflow_call',
            'native_pending_writes', 'native_write_batch',
            'editor_context', 'editor_snapshot_id', 'draft_document', 'draft_mode', 'memory_sources', 'browser_session_id',
            'memory_changes_queued', 'pending_memory_changes', 'memory_write_job_id')):
        return False
    if any(task.interrupts for task in snapshot.tasks):
        return False
    if any(state.get(key) != run[key] for key in ('run_id', 'user_id', 'conversation_id')):
        return False
    results = list((state.get('task_results') or {}).values())
    results.extend(((state.get('previous_run') or {}).get('reusable_results') or {}).values())
    if any(r.get('retrieval_target') in ('memory', 'drafts', 'editor') or r.get('memory_sources')
           or r.get('draft_document') for r in results):
        return False
    if any(r.get('status') == 'succeeded' and (r.get('tool_name') in BUSINESS_TOOLS
           or r.get('private_context') or r.get('live_query') or run_only_web_result(r)) for r in results):
        return False  # These observations do not retain enough resource identity to reauthorize.
    if native and pending[0] in native_nodes:
        from app.graph.native_main_agent import READ_TOOLS, TASK_CONTEXT, PLUGIN_TOOL, DISCOVER_PLUGIN_TOOLS
        # Plugin result bodies can outlive an authorization or marketplace listing.
        # Resume public work only until private results support reauthorization.
        allowed_tools = (set(READ_TOOLS) - BUSINESS_TOOLS.keys() - {PLUGIN_TOOL, DISCOVER_PLUGIN_TOOLS}) | {TASK_CONTEXT}
        calls = state.get('native_pending_calls') or []
        if pending[0] == 'native_execute_tools' and (not calls or any(c.get('name') not in allowed_tools for c in calls)):
            return False
        if await repository.has_memory_write(run['run_id']):
            return False
    elif pending[0] == 'main_agent':
        # Enqueue can have committed before the node output reached Redis. A fresh
        # model decision cannot safely reconstruct that already accepted batch.
        if await repository.has_memory_write(run['run_id']):
            return False
    else:
        actor = 'subagent' if pending[0] == 'main_delegate' else 'main'
        plan = load_execution_plan(state['plan'], actor)
        for task in plan.tasks:
            if task.retrieval_target in ('memory', 'drafts', 'editor'):
                return False
            if actor == 'subagent':
                if task.kind not in ('search', 'analysis'):
                    return False
            else:
                if task.kind not in ('search', 'tool'):
                    return False
                if task.tool_name in BUSINESS_TOOLS:
                    return False
                if task.tool_name and tool_registry.main_tool(task.tool_name).capability not in ('platform_read', 'web_search'):
                    return False
    citations = list(state.get('citations') or [])
    for result in results:
        citations.extend(result.get('citations') or [])
    citations.extend((state.get('delivery_evidence') or {}).get('citations') or [])
    if any(c.get('articleId') and not c.get('sourceHash') for c in citations):
        return False
    for result in [*results, {'citations': state.get('citations') or []},
                   state.get('delivery_evidence') or {}]:
        if any(not c.get('articleId') for c in result.get('citations') or []):
            # Never use recovery-updated updated_at to make an old web snapshot young.
            source_time = result.get('source_run_updated_at') or run.get('created_at')
            if not source_time or instant(source_time) < datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=1):
                return False
    await verify_public_evidence(citations)
    return True
