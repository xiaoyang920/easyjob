"""Native entry points for the existing writing and delegated task graphs."""
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.graph import main_agent as main
from app.graph.staged_plan import DependencyPlan, ExecutionPlan, ExecutionTask, compile_delegate_task
from app.graph.staged_runtime import task_context


DISCOVER_WORKFLOW = 'discover_workflow'
READ_DRAFT = 'read_draft'
WRITE_DRAFT = 'create_article_draft'
DELEGATE = 'delegate_tasks'
LONG_WORKFLOW_TOOLS = frozenset({WRITE_DRAFT, DELEGATE})
CREATE_DRAFT_REQUEST = re.compile(
    r'^(?:你\s*)?(?:(?:请|麻烦|帮我)\s*)*(?:把(?:刚才|上面|这)(?:的|篇|段|个|份)?(?:文章|内容|回答)\s*)?'
    r'(?:(?:写|整理|改)(?:成|为)(?:平台|站内)?草稿|(?:保存|存)(?:成|为|入|到)?草稿(?:箱)?|'
    r'(?:写|生成|创建|新建)(?:一?[份篇个]|一)?(?:新)?(?:平台|站内)?草稿|'
    r'(?:写|生成|创建|新建)(?:一?[份篇个]|一)[^。！？?\n]{1,70}草稿)'
    r'(?!怎么|是什么|的(?:方法|方式|技巧|流程|步骤))')
PLATFORM_DRAFT_REQUEST = re.compile(
    r'^(?:我说的是|我想要的是|我想要|我要的是|我要)\s*(?:一[份篇个])?'
    r'(?:能|可以|可)(?:直接)?发布到(?:我们(?:的)?平台|本站|平台)的(?:一[份篇个])?草稿[。！!\s]*$')
ARTICLE_DRAFT_CLARIFICATION = re.compile(
    r'^(?:我说(?:的)?|我的意思是)\s*[“「"]?写文章[”」"]?\s*[,，]?\s*就是(?:要|指)?\s*'
    r'(?:写|生成|创建|保存为)(?:成)?(?:平台|站内)?草稿[。！!\s]*$')
DRAFT_RETRY_REQUEST = re.compile(
    r'^(?:(?:请|麻烦)\s*)?(?:你\s*)?(?:帮我\s*)?'
    r'(?:(?:重新|再|去|现在)\s*试(?:试|一下|下|一次)|重试(?:一下|下|一次)?)[啊吧呀。！？!?\s]*$')
DRAFT_TOOL_COMMENT = re.compile(
    r'(?:写)?草稿(?:的)?工具(?:肯定|明明|应该|确实)?(?:是)?有(?:的)?[啊吧呀。！!\s]*')
CHAT_ONLY_DRAFT_REQUEST = re.compile(r'(?:不(?:用|要)|无需|先别)(?:自动)?(?:保存|存入草稿箱)|只(?:在|发在)聊天(?:里|中)')

# Only whole, unambiguous follow-ups bypass planning. Instructions with a new
# topic, selection, source restriction or other edits still go through Main.
_SAVE = r'(?:(?:保存|存)(?:成|为|入|到|进)?|(?:写|转|转换)(?:成|为|到))(?:平台|站内|我的)?草稿(?:箱)?'
_FOLLOWUP = re.compile(
    r'(?:请|麻烦|你|帮我|给我|帮忙){0,4}(?:把|将)?'
    r'(?:(?:刚才|上面|以上|前面|上一条|这|那)(?:写的|生成的|的)?这?一?(?:篇|个|份|条)?'
    r'(?:文章|内容|回答|回复|正文|文字|原文)?|原文|它)?'
    rf'(?:(?P<polish>(?:先)?润色(?:一下|下)?(?:后|之后|完)?[，,]?(?:再|并)?{_SAVE})'
    rf'|(?P<rewrite>(?:重新(?:写|生成|撰写)|重写|再写)(?:一?[篇份个])?(?:新的?)?草稿)'
    rf'|(?P<verbatim>(?:直接|原样|原封不动地?|按原文|不改(?:动)?(?:正文|原文|内容)[，,]?){{0,2}}{_SAVE}))'
    r'[吧啊呀。！!]*')


def draft_followup(request):
    match = _FOLLOWUP.fullmatch(re.sub(r'\s+', '', request))
    return match.lastgroup if match else ''


def draft_retry(text):
    # Only strip commentary about the failed attempt, never a new task or cancellation.
    clauses = [part.strip() for part in re.split(r'[，,。！？!?]+', text) if part.strip()]
    return (any(DRAFT_RETRY_REQUEST.fullmatch(part) for part in clauses)
            and all(DRAFT_RETRY_REQUEST.fullmatch(part) or DRAFT_TOOL_COMMENT.fullmatch(part)
                    or part in ('为什么不行', '怎么不行', '怎么回事', '刚才失败了') for part in clauses))


def requested_draft(message, history, previous_run):
    """Carry a direct draft request through an immediate, explicit retry."""
    request = message.strip()
    if draft_retry(request):
        if previous_run.get('saved_draft_id'):
            return ''
        request = next((text.strip() for item in reversed(history) if item.get('role') == 'user'
                        and (text := item.get('content', '')) and not draft_retry(text.strip())), '')
    if request.endswith(('吗', '么', '?', '？')) or CHAT_ONLY_DRAFT_REQUEST.search(request):
        return ''
    if (draft_followup(request) or CREATE_DRAFT_REQUEST.match(request) or PLATFORM_DRAFT_REQUEST.fullmatch(request)
            or ARTICLE_DRAFT_CLARIFICATION.fullmatch(request)):
        return request[:4000]
    return ''


class DiscoverWorkflowArgs(BaseModel):
    model_config = ConfigDict(extra='forbid')
    workflow: Literal['drafts', 'delegation'] = Field(
        description='用户要求操作本人草稿时载入 drafts。有依赖的复杂检索与分析使用 delegation。')


class CreateDraftArgs(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    instruction: str = Field(min_length=1, max_length=4000, description='写作目标、拟定标题、风格与用户要求。')
    depends_on: list[str] = Field(default_factory=list, max_length=8,
        description='基于指定资料、站内或网页内容写作时，先读取实际正文，填本轮成功回读返回的 task_id。禁止填上轮任务号、history_ 目录号或引用编号。')
    required_skills: list[str] = Field(default_factory=list, max_length=4)
    requires_evidence: bool = Field(default=False, description='基于指定资料或检索结果写作时设为 true。')
    draft_source_task_id: str | None = Field(default=None, pattern=r'^[a-z][a-z0-9_]{0,39}$',
        description='更新现有草稿须提供读取该草稿全文的任务 ID，并同时列入 depends_on。新建时省略。')


def rewrite_sources(state):
    """Only fresh searches and readbacks of those searches can seed a rewrite."""
    results = state.get('task_results') or {}
    fresh = {tid for tid, result in results.items()
             if result.get('kind') == 'search' and result.get('retrieval_target') == 'knowledge'
             and result.get('status') == 'succeeded' and not result.get('previous_run_id')
             and not result.get('source_context')}
    return fresh | {tid for tid, result in results.items() if result.get('status') == 'succeeded'
                    and any(span.get('source_task_id') in fresh for span in result.get('result_reads', []))}


def workflow_schemas(state):
    if not state.get('native_full'):
        return []
    # Activation is enforced by workflow_plan, not by changing the provider's tool prefix.
    return [
        {'name': DISCOVER_WORKFLOW, 'description': '载入尚未在 active_workflows 中启用的流程。',
         'parameters': DiscoverWorkflowArgs.model_json_schema()},
        {'name': WRITE_DRAFT,
         'description': '需启用 drafts。用户要求草稿且已有足够主题、提纲或资料时单独调用。生成或更新一篇草稿，核验后等待用户确认保存。',
         'parameters': CreateDraftArgs.model_json_schema()},
        {'name': DELEGATE, 'description': '需启用 delegation。单独调用以委派有依赖的检索和分析任务，使用任务 ID 连接结果。',
         'parameters': DependencyPlan.model_json_schema()},
    ]


class DraftDependencyUnavailable(ValueError):
    def __init__(self, missing):
        super().__init__('请先读取依赖资料的正文。')
        self.missing = missing


def workflow_plan(state, call, round_number, view):
    enabled = state.get('native_workflows') or ()
    if call['name'] == WRITE_DRAFT:
        if 'drafts' not in enabled or state.get('business_complete'):
            raise ValueError('请先载入草稿工具。本轮仅处理一篇草稿。')
        args = CreateDraftArgs.model_validate(call['args'])
        if state.get('draft_mode') == 'rewrite':
            if args.draft_source_task_id or not rewrite_sources(state).intersection(args.depends_on):
                raise ValueError('重写需要本轮重新检索的资料，并新建草稿。')
        task = ExecutionTask(task_id=f'draft_{round_number}', actor='main', kind='writing', **args.model_dump())
        tasks, action = [task], 'write_draft'
    else:
        if 'delegation' not in enabled:
            raise ValueError('请先载入委派工具。')
        args = DependencyPlan.model_validate(call['args'])
        tasks, action = [compile_delegate_task(task) for task in args.tasks], 'delegate'
        if 'web_search' in state.get('restricted_capabilities', ()) and any(task.allow_web for task in tasks):
            raise ValueError('当前来源限制禁止委派联网检索。')
    # Whole dependencies are passed to workers. Keep index-only observations out
    # until explicitly re-read into a narrower result.
    task_ids = {task.task_id for task in tasks}
    missing = [dep for task in tasks for dep in task.depends_on if dep not in task_ids and
               (dep not in view or view[dep].get('content_scope') in ('index_only', 'shared_result'))]
    if missing:
        if action == 'write_draft':
            raise DraftDependencyUnavailable(missing)
        raise ValueError('请先读取依赖资料的正文。')
    if action == 'write_draft':
        # Use the same full-draft version and evidence checks as the worker.
        task_context(state, tasks[0])
    plan = ExecutionPlan(tasks=tasks)
    update = main.validate_execution_plan(state, plan, round_number, action=action)
    if update.get('stop_reason'):
        raise ValueError('该流程已达到任务预算或请求重复。')
    return action, update
