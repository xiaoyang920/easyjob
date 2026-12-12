"""Native entry points for the existing writing and delegated task graphs."""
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
WORKFLOW_NAMES = ('drafts', 'delegation')


class DiscoverWorkflowArgs(BaseModel):
    model_config = ConfigDict(extra='forbid')
    workflow: Literal['drafts', 'delegation'] = Field(
        description='drafts 读取本人草稿或生成待审批草稿；delegation 执行有依赖的复杂检索和分析。')


class CreateDraftArgs(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    instruction: str = Field(min_length=1, max_length=4000, description='写作目标、拟定标题、风格与用户要求。')
    depends_on: list[str] = Field(default_factory=list, max_length=8, description='本轮已完成的资料任务 ID。')
    required_skills: list[str] = Field(default_factory=list, max_length=4)
    requires_evidence: bool = Field(default=False, description='基于指定资料或检索结果写作时设为 true。')
    draft_source_task_id: str | None = Field(default=None, pattern=r'^[a-z][a-z0-9_]{0,39}$',
        description='更新现有草稿须提供读取该草稿全文的任务 ID，并同时列入 depends_on。新建时省略。')


def workflow_schemas(state):
    if not state.get('native_full'):
        return []
    enabled = set(state.get('native_workflows') or ())
    tools = []
    missing = [name for name in WORKFLOW_NAMES if name not in enabled]
    if missing:
        discovery = DiscoverWorkflowArgs.model_json_schema()
        discovery['properties']['workflow']['enum'] = missing
        tools.append({'name': DISCOVER_WORKFLOW, 'description': '按需载入尚未启用的流程工具', 'parameters': discovery})
    if 'drafts' in enabled and not state.get('business_complete'):
        tools.append({'name': WRITE_DRAFT, 'description': '生成或更新一篇草稿，核验后等待用户审批保存',
                      'parameters': CreateDraftArgs.model_json_schema()})
    if 'delegation' in enabled:
        tools.append({'name': DELEGATE, 'description': '委派有依赖的检索和分析任务，使用任务 ID 连接结果',
                      'parameters': DependencyPlan.model_json_schema()})
    return tools


def workflow_plan(state, call, round_number, view):
    enabled = state.get('native_workflows') or ()
    if call['name'] == WRITE_DRAFT:
        if 'drafts' not in enabled or state.get('business_complete'):
            raise ValueError('请先载入草稿工具。本轮仅处理一篇草稿。')
        args = CreateDraftArgs.model_validate(call['args'])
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
    if any(dep not in task_ids and (dep not in view or view[dep].get('content_scope') in ('index_only', 'shared_result'))
           for task in tasks for dep in task.depends_on):
        raise ValueError('请先读取依赖资料的正文。')
    if action == 'write_draft':
        # Use the same full-draft version and evidence checks as the worker.
        task_context(state, tasks[0])
    plan = ExecutionPlan(tasks=tasks)
    update = main.validate_execution_plan(state, plan, round_number, action=action)
    if update.get('stop_reason'):
        raise ValueError('该流程已达到任务预算或请求重复。')
    return action, update
