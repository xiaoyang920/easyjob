"""Shared Phase 0 input and result contracts for chat and resume protocols."""
import logging
import json
import asyncio
import re

from fastapi import HTTPException

from app.config import GEMINI_PROVIDERS, available_chat_models, settings, use_llm_provider
from app.graph.state_factory import create_initial_state
from app.services.article_delivery import present_answer
from app.services.multimodal import validate_current_images
from app.services.run_repository import run_repository, digest
from app.services.durable_jobs import durable_jobs
from app.services.article_context import article_context_service
from app.services.run_metrics import RunMetrics, metrics_from
from app.services.executor_heartbeat import maintain_executor
from app.services.run_history import run_history
from app.services.delivery_outcome import incomplete_delivery
from app.services.capability_switches import capability_switches

log = logging.getLogger(__name__)


def interrupt_payload(snapshot):
    if snapshot.next:
        for task in snapshot.tasks:
            if task.interrupts:
                return task.interrupts[0].value
    return None


def unique_items(items: list[dict], key: str) -> list[dict]:
    seen = set()
    result = []
    for item in items or []:
        value = str(item.get(key) or "")
        if value and value not in seen:
            seen.add(value)
            result.append(item)
    return result


def public_run_result(raw):
    """Recovery artifacts/input anchors stay server-side, outside response payloads."""
    if raw is None:
        return None
    result = json.loads(raw) if isinstance(raw, str) else raw
    public = {key: value for key, value in result.items() if key not in ('progress', 'user_message_id', 'draft_commit', 'task_context', 'context_usage', 'activity_events')
              and not key.startswith('tool_write_')}
    if incomplete_delivery(result):
        public['delivery_status'] = 'incomplete'
    return present_answer(public)


class RunService:
    def __init__(self, conversations, memory, repository=run_repository, jobs=durable_jobs, articles=article_context_service, history=run_history):
        self.conversations = conversations
        self.memory = memory
        self.jobs = jobs
        self.repository = repository
        self.articles = articles
        self.history = history

    async def continuation_target(self, request):
        """A bare control command resumes the latest run, never asks Main to guess."""
        if (request.conversation_id is None or request.image_paths
                or getattr(request, 'browser_session_id', None)
                or getattr(request, 'editor_context', None) is not None
                or getattr(request, 'writing_context', None) is not None
                or not re.fullmatch(r'(?:继续|重试|继续上次任务|继续上次未完成任务)[。.!！\s]*', request.message.strip())):
            return None
        await self.conversations.require_owner(request.conversation_id, request.user_id)
        await self.conversations.resolve_origin(request.conversation_id, request.user_id, request.origin_article_id)
        run = await self.repository.latest(request.conversation_id, request.user_id)
        if not run:
            return None
        run = await self.reconcile_saved(run)
        if run['status'] == 'awaiting_approval':
            raise HTTPException(409, '上次任务正在等待确认，请使用确认或拒绝按钮。')
        if run['status'] == 'awaiting_browser_resume':
            raise HTTPException(409, '上次浏览器任务正在等待确认，请使用任务卡片。')
        return run if run['status'] in ('running', 'failed', 'expired', 'cancelled') else None

    async def prepare_chat(self, request, graph, admission_ticket=None):
        await capability_switches.sync()
        requested_provider = getattr(request, 'model_provider', None)
        if requested_provider and requested_provider not in available_chat_models():
            raise HTTPException(422, '所选模型暂不可用，请切换模型后重试。')
        provider = requested_provider or settings.LLM_PROVIDER
        requested_thinking = getattr(request, 'thinking_level', None)
        thinking_level = requested_thinking if provider in GEMINI_PROVIDERS else None
        for image in request.image_paths or []:
            normalized = image.replace("\\", "/")
            if not normalized.startswith(f"ai-chat/{request.user_id}/") or ".." in normalized.split("/"):
                raise HTTPException(403, "图片不属于当前用户的上传目录")
        is_new = request.conversation_id is None
        conv_id = request.conversation_id
        request_id = str(request.request_id)
        origin = request.origin_article_id
        if not is_new:
            origin = await self.conversations.resolve_origin(conv_id, request.user_id, origin)
        editor = getattr(request, 'editor_context', None)
        if editor and getattr(editor, 'collaboration', None):
            from app.services.editor_tools import authorize_selection
            await authorize_selection(request.user_id, editor)
        writing = getattr(request, 'writing_context', None)
        if writing is not None:
            if origin is not None:
                raise HTTPException(422, '草稿写作不能使用公开文章问答的来源')
            from app.services.writing_conversations import bind_writing, require_writing_article
            if is_new:
                await require_writing_article(request.user_id, writing.article_id)
            else:
                await bind_writing(conv_id, request.user_id, writing)
        # Validate current visibility before creating a conversation or appending
        # user messages. This read is repeated on every new execution, not cached
        # in history or trusted from a browser-supplied article body.
        article = None
        if origin is not None:
            try:
                article = await self.articles.load(origin)
            except HTTPException as exc:
                # An unavailable source stops creation from that article. An
                # existing conversation can continue on other topics, without
                # treating an old historical snapshot as current article data.
                if is_new or exc.status_code != 404:
                    raise
        inputs = {"message": request.message, "images": request.image_paths or []}
        if strategy := getattr(request, 'native_answer_strategy', None):
            inputs['native_answer_strategy'] = strategy
        if requested_provider:
            inputs['model_provider'] = requested_provider
        if thinking_level:
            inputs['thinking_level'] = thinking_level
        if editor:
            inputs['editor_context'] = editor.model_dump(mode='json', exclude_none=True)
        if origin is not None:
            inputs["origin_article_id"] = origin
        if writing is not None:
            inputs['writing_context'] = writing.model_dump(mode='json')
        browser_session = getattr(request, 'browser_session_id', None)
        if browser_session:
            inputs['browser_session_id'] = browser_session
        from app.services.browser_control import extension_id
        browser_on_demand = bool(getattr(request, 'browser_on_demand', False) and not browser_session)
        if browser_on_demand:
            inputs['browser_on_demand'] = True
        allow_web = getattr(request, 'allow_web', True)
        if allow_web is False:
            inputs['allow_web'] = False
        input_hash = digest(inputs)
        previous = await self.repository.find_request(request.user_id, request_id)
        if previous:
            if previous["input_hash"] != input_hash or (conv_id is not None and conv_id != previous["conversation_id"]):
                raise HTTPException(409, "幂等请求与原始输入不一致")
            await self.conversations.resolve_origin(previous["conversation_id"], request.user_id, origin)
            previous = await self.reconcile_saved(previous)
            if previous["status"] not in ("succeeded", "awaiting_approval", "awaiting_browser_resume"):
                raise HTTPException(409, "请求正在执行或已失败，请查询运行状态")
            return previous["conversation_id"], self.config(previous, replay=True), None
        experiment = settings.AGENT_MAIN_LOOP_MODE
        if strategy and experiment not in ('readonly_experiment', 'phase2_experiment', 'native_stream'):
            raise HTTPException(409, '原生工具循环实验未开启')
        full_native = experiment == 'native_stream'
        if full_native:
            strategy = strategy or 'stream'
        if browser_session:
            from app.security.delegation import current_identity
            from app.services.browser_control import browser
            browser.require_link(current_identity.get(), browser_session, conv_id)
            if conv_id:
                await self.reconcile_browser_pause(await self.repository.latest(conv_id, request.user_id))
        if is_new:
            extra = {'is_writing': True, 'writing_article_id': writing.article_id} if writing is not None else {}
            conv_id = await self.conversations.create_conversation(request.user_id, origin_article_id=origin, **extra)
        run, created = await self.repository.create(conv_id, request.user_id, request_id, input_hash)
        if not created:
            raise HTTPException(409, "请求已经存在")
        config = self.config(run, repository=self.repository)
        config['configurable']['llm_provider'] = provider
        config['configurable']['thinking_level'] = thinking_level
        try:
            if browser_session:
                browser.bind(current_identity.get(), browser_session, conv_id, run['run_id'])
            if admission_ticket:
                await self.repository.bind_admission(run['run_id'], run['execution_token'], admission_ticket)
                config['configurable']['admission_ticket'] = run['execution_token']
            async with maintain_executor(self.repository, config):
                with use_llm_provider(provider, thinking_level):
                    context = await self.conversations.get_context_for_llm(conv_id)
                message_id = await self.conversations.add_message(conv_id, "user", request.message, image_paths=request.image_paths)
                if message_id:
                    config['configurable']['user_message_id'] = str(message_id)
                if message_id and hasattr(self.repository, 'record_input'):
                    await self.repository.record_input(run['run_id'], run['execution_token'], message_id)
                await asyncio.to_thread(validate_current_images, request.image_paths, request.user_id)
                message = request.message
                # No embedding or recall model on this path.
                memory_context = await self.memory.load_context(request.user_id, conv_id)
                previous_run, reusable, public_index = {}, {}, {}
                draft_request, draft_mode, draft_source = '', '', {}
                if full_native:
                    from app.graph.native_workflows import draft_followup, requested_draft
                    if not is_new:
                        previous_run, _ = await self.history.previous(conv_id, request.user_id, run['run_id'], summary_only=True)
                    if not browser_session:
                        draft_request = requested_draft(message, context, previous_run)
                    if draft_request and not (editor or writing or request.image_paths or origin):
                        draft_mode = draft_followup(draft_request)
                    if not is_new and draft_mode:
                        draft_source = await self.conversations.draft_source(conv_id, request.user_id)
                    elif not is_new:
                        public_index = await self.history.public_directory(conv_id, request.user_id, run['run_id'])
                elif not is_new:
                    previous_run, reusable = await self.history.previous(conv_id, request.user_id, run['run_id'])
        except BaseException:
            await self.repository.fail(run["run_id"], run["execution_token"])
            raise
        state = create_initial_state(request.user_id, message, context)
        state['llm_provider'] = provider
        state['thinking_level'] = thinking_level
        state['user_message_id'] = str(message_id) if message_id else None
        if not is_new and hasattr(self.history, 'task_context'):
            state['task_context'] = await self.history.task_context(conv_id, request.user_id, run['run_id'])
        state.update(run_id=run["run_id"], execution_token=run["execution_token"],
                     conversation_id=conv_id, memory_source_message=request.message, **memory_context)
        state['user_image_paths'] = list(request.image_paths or [])
        state["origin_article_id"] = origin
        state['editor_context'] = inputs.get('editor_context', {})
        if location := getattr(request, 'approximate_location', None):
            state['approximate_location'] = location
        if browser_session:
            state['browser_session_id'] = browser_session
        state.update(browser_on_demand=browser_on_demand and bool(extension_id()),
                     browser_request=None, browser_authorization={}, browser_denied_origins=[])
        state['previous_run'] = {**previous_run, 'reusable_results': reusable} if previous_run else {}
        state['public_source_index'] = public_index
        if strategy and (full_native or not (browser_session or request.image_paths)):
            from app.graph.native_main_agent import native_run_options, source_restrictions
            state.update(native_run_options(message, strategy, state.get('task_context'),
                                            phase_two=experiment in ('phase2_experiment', 'native_stream'),
                                            has_editor=bool(editor), full=full_native))
            if full_native:
                from app.graph.tool_router import pilot_features
                state['native_tool_features'] = pilot_features(state['user_id'])
                state['native_draft_request'] = draft_request
                if draft_mode:
                    state.update(draft_mode=draft_mode, draft_source=draft_source)
                if draft_request:
                    from app.services.answer_stream import has_tool_markup
                    state['history_messages'] = [
                        item if item.get('role') != 'assistant' or not has_tool_markup(item.get('content') or '')
                        else {**item, 'content': '该回复的工具调用格式无效，未生成可用结果。'}
                        for item in context
                    ]
                    state['restricted_capabilities'] = sorted(
                        set(state['restricted_capabilities']) | source_restrictions(draft_request))
                if writing is not None or draft_request:
                    state['native_workflows'] = ['drafts']
            if full_native and browser_session:
                state['native_browser_task'] = {'goal': message, 'url': None, 'step': 0}
        if allow_web is False:
            state['restricted_capabilities'] = sorted(set(state.get('restricted_capabilities') or ()) | {'web_search'})
        if origin is not None and article is None:
            state["article_context"] = {"article_id": str(origin), "availability": "unavailable",
                "notice": "来源文章已不可读；历史中的旧正文不代表当前版本。可以继续讨论其他主题或检索其他文章。"}
        if article is not None:
            state["article_context"] = {key: value for key, value in article.items()
                                        if key not in ("content", "citation")}
            source = {**self.articles.evidence(article), "source_context": True}
            state["task_results"] = {source["task_id"]: source}
        return conv_id, config, state

    @staticmethod
    def config(run, replay=False, repository=None):
        if settings.AUTH_DELEGATION_ENABLED and run.get('auth_sid'):
            from app.security.delegation import current_identity
            if current_identity.get() is None:
                current_identity.set({'user_id':run['user_id'],'sid':run['auth_sid'],'version':run['auth_version']})
        previous = json.loads(run.get('result_json') or '{}').get('metrics')
        persist = (lambda metrics: repository.persist_metrics(run['run_id'], run['execution_token'], metrics)) \
                  if repository and hasattr(repository, 'persist_metrics') else None
        return {"configurable": {"thread_id": f"run_{run['run_id']}", "run_id": run["run_id"],
                                 "recovery_generation": run.get('recovery_count', 0),
                                 "execution_token": run["execution_token"], "replay": replay},
                "callbacks": [] if replay else [RunMetrics(previous, persist=persist)],
                "recursion_limit": max(80, 2 * (settings.MAIN_MAX_ROUNDS + settings.BROWSER_MAX_STEPS) + 12)}

    @staticmethod
    def recovery_candidate(run):
        result = run.get('result_json') or '{}'
        result = json.loads(result) if isinstance(result, str) else result
        return (run['status'] in ('failed', 'expired', 'cancelled') and not run.get('draft_article_id')
                and not result.get('draft_commit'))

    async def recovery_snapshot(self, run, graph):
        if not self.recovery_candidate(run):
            return None
        try:
            snapshot = await graph.aget_state(self.config(run))
            from app.services.checkpoint_recovery import validate_snapshot
            if not await validate_snapshot(snapshot, run, self.repository):
                return None
            if 'user_profile' in snapshot.values or 'active_constraints' in snapshot.values:
                current = await self.memory.load_context(run['user_id'], run['conversation_id'])
                if any(snapshot.values.get(key) != current.get(key) for key in ('user_profile', 'active_constraints')):
                    return None
        except Exception as exc:
            # A missing/incompatible/unavailable checkpoint must not break history polling.
            log.info('Checkpoint recovery unavailable: %s', type(exc).__name__)
            return None
        return snapshot

    async def prepare_recovery(self, rid, uid, graph, ticket):
        run = await self.repository.get(rid)
        if not run or run['user_id'] != uid:
            raise HTTPException(404, '运行不存在')
        await self.conversations.require_owner(run['conversation_id'], uid)
        if run['status'] == 'running':
            await self.repository.expire_existing(run['conversation_id'], uid, rid)
            run = await self.repository.get(rid)
            if run['status'] == 'running':
                config = self.config(run, replay=True)
                config['configurable']['reconnect'] = True
                return run['conversation_id'], config
        snapshot = await self.recovery_snapshot(run, graph)
        if snapshot is None:
            raise HTTPException(409, '上次任务的检查点已失效或不支持恢复，请重新描述任务后再发送。')
        run = await self.repository.claim_recovery(run['conversation_id'], uid, rid)
        try:
            await self.repository.bind_admission(rid, run['execution_token'], ticket)
        except BaseException:
            await self.repository.fail(rid, run['execution_token'])
            raise
        config = self.config(run, repository=self.repository)
        config['configurable']['llm_provider'] = snapshot.values.get('llm_provider')
        config['configurable']['thinking_level'] = snapshot.values.get('thinking_level')
        config['configurable']['admission_ticket'] = run['execution_token']
        config['configurable']['checkpoint_recovery'] = True
        config['configurable']['recovery_generation'] = run.get('recovery_count', 0)
        config['configurable']['recovery_input_id'] = json.loads(run.get('result_json') or '{}').get('user_message_id')
        return run['conversation_id'], config

    async def reconnect_config(self, rid, uid):
        """A live producer needs no new execution admission or graph invocation."""
        run = await self.repository.get(rid)
        if not run or run['user_id'] != uid:
            raise HTTPException(404, '运行不存在')
        await self.conversations.require_owner(run['conversation_id'], uid)
        if run['status'] != 'running':
            return None
        await self.repository.expire_existing(run['conversation_id'], uid, rid)
        run = await self.repository.get(rid)
        return self.config(run, replay=True) if run['status'] == 'running' else None

    async def approval_conflict(self, rid, detail):
        try:
            await self.repository.event(rid, 'approval', 'conflict')
        except Exception as exc:
            log.warning('审批冲突监控写入失败: %s', type(exc).__name__)
        return HTTPException(409, detail)

    async def prepare_resume(self, request, graph, admission_ticket=None):
        await self.conversations.require_owner(request.conversation_id, request.user_id)
        current = await self.repository.get(str(request.run_id))
        if not current or current["conversation_id"] != request.conversation_id or current["user_id"] != request.user_id:
            raise HTTPException(409, "审批运行不存在")
        config = self.config(current)
        snapshot = await graph.aget_state(config)
        payload = interrupt_payload(snapshot)
        if snapshot.values.get("cancelled") or payload is None:
            raise await self.approval_conflict(str(request.run_id), "当前会话没有可恢复的审批")
        approval_id = getattr(request, 'approval_id', None)
        edited = getattr(request, 'edited_draft', None)
        if payload.get('kind') == 'tool_approval':
            matches = approval_id and not request.draft_hash and payload.get('approvalId') == approval_id
            decisions = getattr(request, 'decisions', None)
            if 'items' in payload and edited is None:
                from app.services.tool_approval import validate_decisions
                try:
                    validate_decisions(payload, request.action, decisions)
                except ValueError as exc:
                    raise HTTPException(422, str(exc)) from exc
            elif request.action not in ('approve', 'reject') or edited is not None or decisions is not None:
                raise HTTPException(422, '工具审批只支持确认或拒绝')
        else:
            if getattr(request, 'decisions', None) is not None:
                raise HTTPException(422, '草稿不接受批量审批')
            matches = not approval_id and request.draft_hash and payload.get('draftHash') == request.draft_hash
        if not matches:
            raise await self.approval_conflict(str(request.run_id), "审批内容与检查点版本不一致")
        if edited is not None:
            if request.action == 'reject':
                raise HTTPException(422, "放弃保存时不能提交编辑内容")
            # Validate before claiming the run, so invalid edits leave approval usable.
            from app.graph.staged_runtime import invalid_references
            allowed = payload.get('citations', [])
            old_markers = invalid_references(payload.get('draft', ''), allowed)
            if invalid_references(edited.content, allowed) - old_markers:
                raise HTTPException(422, "编辑内容包含未知引用编号，请保留已有引用或移除无效引用")
        try:
            run = await self.repository.claim_resume(request.conversation_id, request.user_id,
                                                   str(request.run_id), request.draft_hash,
                                                   **({'approval_id': approval_id} if approval_id else {}))
        except HTTPException as exc:
            if exc.status_code == 409:
                await self.approval_conflict(str(request.run_id), str(exc.detail))
            raise
        config = self.config(run, repository=self.repository)
        config['configurable']['llm_provider'] = snapshot.values.get('llm_provider')
        config['configurable']['thinking_level'] = snapshot.values.get('thinking_level')
        if admission_ticket:
            try:
                await self.repository.bind_admission(run['run_id'], run['execution_token'], admission_ticket)
                config['configurable']['admission_ticket'] = run['execution_token']
            except BaseException:
                await self.repository.fail(run['run_id'], run['execution_token'])
                raise
        # Inputs do not re-enter the planner. The runtime config carries the
        # new fencing token; generated content remains in its original checkpoint.
        return request.conversation_id, config

    async def reconcile_browser_pause(self, run):
        if not run or run['status'] != 'awaiting_browser_resume':
            return run
        from app.security.delegation import current_identity
        from app.services.browser_control import browser
        identity = current_identity.get()
        if not identity or run.get('auth_sid') != identity['sid']:
            return run
        payload = json.loads(run.get('result_json') or '{}').get('interrupted') or {}
        if payload.get('kind') != 'browser_takeover':
            return run
        link = browser.owned(identity)
        if payload.get('pauseId') and (not link or link.id != payload.get('browserSessionId')):
            await self.repository.expire_browser_pause(run['conversation_id'], run['user_id'], run['run_id'], payload['pauseId'])
            return await self.repository.get(run['run_id'])
        return run

    async def _pending_browser_authorization(self, request, identity):
        cid, uid, rid = request.conversation_id, identity['user_id'], str(request.run_id)
        await self.conversations.require_owner(cid, uid)
        run = await self.repository.get(rid)
        if not run or run['conversation_id'] != cid or run['user_id'] != uid:
            raise HTTPException(404, '运行不存在')
        if run.get('auth_sid') != identity['sid']:
            raise HTTPException(409, '请回到发起任务的登录会话继续')
        payload = json.loads(run.get('result_json') or '{}').get('interrupted') or {}
        if (run['status'] != 'awaiting_browser_resume' or payload.get('kind') != 'browser_authorization'
                or payload.get('runId') != rid or payload.get('pauseId') != str(request.pause_id)):
            raise HTTPException(409, '这次浏览器请求已处理')
        return run, payload

    async def browser_authorization_ticket(self, request, identity):
        import time
        from app.services.browser_control import browser, extension_id
        run, payload = await self._pending_browser_authorization(request, identity)
        if not extension_id():
            raise HTTPException(404, '当前站点尚未启用浏览器扩展')
        if payload['expiresAt'] <= time.time() * 1000:
            raise HTTPException(409, '浏览器授权已过期，请用已有资料继续')
        return browser.prepare(identity, run['conversation_id'],
                               authorization=(run['run_id'], payload['pauseId']),
                               authorization_expires_at=payload['expiresAt'])

    async def prepare_browser_authorization(self, request, identity, graph, ticket):
        import time
        from app.services.browser_control import browser
        current, saved = await self._pending_browser_authorization(request, identity)
        rid, cid, uid = current['run_id'], current['conversation_id'], current['user_id']
        pause_id = saved['pauseId']
        snapshot = await graph.aget_state(self.config(current))
        payload = interrupt_payload(snapshot) or {}
        if payload != saved:
            raise HTTPException(409, '运行断点已失效')
        link = browser.owned(identity)
        if request.decision == 'allow':
            if saved['expiresAt'] <= time.time() * 1000:
                raise HTTPException(409, '浏览器授权已过期，请用已有资料继续')
            if (not link or not link.scoped or not link.socket or link.conversation != cid or link.paused or link.busy
                    or link.run not in (None, rid)
                    or link.pending_authorization not in (None, pause_id)):
                raise HTTPException(409, '浏览器尚未连接，请重试或用已有资料继续')
        run = await self.repository.claim_browser_resume(cid, uid, rid, pause_id)
        token = run['execution_token']
        try:
            await self.repository.bind_admission(rid, token, ticket)
            await self.repository.assert_executor(rid, token)
        except BaseException:
            await asyncio.shield(self.repository.fail(rid, token))
            raise
        if link and link.pending_authorization == pause_id:
            if request.decision == 'allow':
                link.pending_authorization = None
            else:
                link.close()
        config = self.config(run, repository=self.repository)
        config['configurable'].update(admission_ticket=token, llm_provider=snapshot.values.get('llm_provider'),
            thinking_level=snapshot.values.get('thinking_level'), browser_session_id=link.id if link else None,
            browser_authorization_pause_id=pause_id, browser_authorization_decision=request.decision)
        return config

    async def prepare_browser_resume(self, request, identity, graph, ticket):
        from app.services.browser_control import browser, send_action, BROWSER_RESUME_EXPIRED
        cid, uid = request.conversation_id, identity['user_id']
        rid, pause_id = str(request.run_id), str(request.pause_id)
        await self.conversations.require_owner(cid, uid)
        current = await self.repository.get(rid)
        if not current or current['conversation_id'] != cid or current['user_id'] != uid:
            raise HTTPException(404, '运行不存在')
        if current['status'] != 'awaiting_browser_resume':
            raise HTTPException(409, '这次浏览器暂停已处理')
        if current.get('auth_sid') and current['auth_sid'] != identity['sid']:
            raise HTTPException(409, '请回到接手浏览器的登录会话继续')
        saved = json.loads(current.get('result_json') or '{}').get('interrupted') or {}
        if saved.get('kind') != 'browser_takeover' or saved.get('pauseId') != pause_id:
            raise HTTPException(409, '这次浏览器暂停已处理')
        snapshot = await graph.aget_state(self.config(current))
        payload = interrupt_payload(snapshot) or {}
        link = browser.owned(identity)
        if (not link or not link.socket or link.id != saved.get('browserSessionId') or link.conversation != cid
                or link.run != rid or not link.paused or link.pause_id != pause_id
                or payload.get('kind') != 'browser_takeover' or payload.get('runId') != rid or payload.get('pauseId') != pause_id
                or payload.get('browserSessionId') != link.id):
            # A competing resume can have already claimed the row. The guarded
            # expiration cannot invalidate that new execution generation.
            await self.repository.expire_browser_pause(cid, uid, rid, pause_id)
            raise HTTPException(409, BROWSER_RESUME_EXPIRED)
        await self.repository.expire_existing(cid, uid, rid)
        run = await self.repository.claim_browser_resume(cid, uid, rid, pause_id)
        token = run['execution_token']
        try:
            await self.repository.bind_admission(rid, token, ticket)
            await self.repository.assert_executor(rid, token)
            ack = await send_action(link, {'kind': 'resume', 'pauseId': pause_id})
            if ack.status not in ('ok', 'origin_confirmation') or not link.live():
                raise ConnectionError()
            await self.repository.assert_executor(rid, token)
            link.clear_observations()
        except BaseException as error:
            link.close()
            await asyncio.shield(self.repository.fail(rid, token))
            if isinstance(error, ConnectionError):
                raise HTTPException(409, BROWSER_RESUME_EXPIRED) from None
            raise
        config = self.config(run, repository=self.repository)
        config['configurable']['llm_provider'] = snapshot.values.get('llm_provider')
        config['configurable']['thinking_level'] = snapshot.values.get('thinking_level')
        config['configurable'].update(admission_ticket=token, browser_session_id=link.id, browser_resume_pause_id=pause_id)
        return config

    async def finish(self, conv_id: int, user_id: int, snapshot, config=None, *, activity_events=None) -> dict:
        values = snapshot.values
        from app.models.task_context import update_task_context
        result = {
            "reply": values.get("final_reply") or "",
            "editor_edits": values.get('editor_edits') or [],
            "articles": unique_items(values.get("article_cards"), "articleId"),
            "citations": unique_items(values.get("citations"), "id"),
            "draft_article_id": values.get("draft_article_id"),
            "interrupted": interrupt_payload(snapshot),
            "cancelled": bool(values.get("cancelled")),
            "task_context": update_task_context(values),
            "context_usage": (values.get('context_compaction') or {}).get('breakdown', {}),
        }
        if activity_events:
            result['activity_events'] = activity_events
        if metrics := metrics_from(config):
            result['metrics'] = metrics
        if values.get('main_loop_mode') == 'native_tools':
            result['main_loop_mode'] = values['main_loop_mode']
            result['native_phase_two'] = values.get('native_phase_two', False)
            result['native_answer_strategy'] = values.get('native_answer_strategy')
            result['native_semantic_review'] = values.get('native_semantic_review', False)
        if result["interrupted"] is not None or result["cancelled"]:
            if config and result["interrupted"] is not None:
                cfg = config["configurable"]
                status = ('awaiting_browser_resume' if result['interrupted'].get('kind') in ('browser_takeover', 'browser_authorization')
                          else 'awaiting_approval')
                await self.repository.settle(conv_id, user_id, cfg["run_id"], cfg["execution_token"], status, result)
                if status == 'awaiting_browser_resume':
                    cfg['browser_paused'] = True
            return result
        if snapshot.next or not result["reply"].strip():
            raise RuntimeError("运行未完成或未产生有效回复")
        if values.get('stop_reason') and not result['draft_article_id']:
            result['delivery_status'] = 'incomplete'
        if audit := values.get('grounding_audit'):
            result['grounding_audit'] = audit
            from app.graph.staged_runtime import used_evidence
            evidence = values.get('delivery_evidence') or {}
            result['citations'], result['articles'] = used_evidence(result['reply'],
                unique_items(evidence.get('citations', result['citations']), 'id'),
                unique_items(evidence.get('article_cards', result['articles']), 'articleId'))
        async def append_message():
            await self.conversations.add_message(
                conv_id, "assistant", result["reply"], article_cards=result["articles"] or None,
                citations=result["citations"] or None, draft_article_id=result["draft_article_id"], postprocess=False,
                **({'run_id': config['configurable']['run_id']} if config else {}))
        if config:
            cfg = config["configurable"]
            result = await self.repository.settle(conv_id, user_id, cfg["run_id"], cfg["execution_token"],
                                                  "succeeded", result, append_message)
            await self.conversations.invalidate_cache(conv_id)
        else:
            await append_message()
        return public_run_result(result)

    async def cached_result(self, config):
        run = await self.repository.get(config["configurable"]["run_id"])
        return public_run_result(run["result_json"])

    async def reconcile_saved(self, run):
        if run["status"] == "running" and run["draft_article_id"]:
            recovered = {"reply": "草稿已保存到草稿箱，可继续编辑。", "articles": [], "citations": [],
                         "draft_article_id": run["draft_article_id"], "interrupted": None, "cancelled": False}
            async def append_recovered():
                await self.conversations.add_message(run["conversation_id"], "assistant", recovered["reply"],
                                                    draft_article_id=run["draft_article_id"], postprocess=False, run_id=run['run_id'])
            await self.repository.settle(run["conversation_id"], run["user_id"], run["run_id"],
                                          run["execution_token"], "succeeded", recovered, append_recovered)
            await self.conversations.invalidate_cache(run["conversation_id"])
            run = await self.repository.get(run["run_id"])
        return run

    async def shutdown(self):
        pass  # Durable worker lifetime belongs to the FastAPI lifespan.
