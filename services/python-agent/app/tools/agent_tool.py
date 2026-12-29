"""Typed, explicitly registered read-only business tools. No auto-discovery."""
from dataclasses import dataclass
import inspect
import json
from typing import Callable, Literal, get_args, get_type_hints

from pydantic import BaseModel, ConfigDict, JsonValue, create_model

from app.models.tool_args import ToolArgs
from app.services.tool_cache import CachePolicy


@dataclass(frozen=True, slots=True)
class ToolContext:
    user_id: int
    conversation_id: int | None
    run_id: str
    refresh: bool = False
    cache_allowed: bool = False


class ToolResult(BaseModel):
    """Business data only. A tool cannot set execution status, citations or access flags."""
    model_config = ConfigDict(extra='forbid', strict=True, frozen=True, allow_inf_nan=False)
    data: JsonValue

    def render(self):
        return json.dumps(self.data, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


@dataclass(frozen=True)
class AgentTool:
    name: str
    label: str
    capability: str
    visibility: Literal['private', 'public', 'run_only']
    timeout_seconds: int
    cache: CachePolicy | None
    description: str
    args: type[ToolArgs]
    handler: Callable
    cache_guard: Callable | None = None
    keywords: tuple[str, ...] = ()
    namespace: str = ''


_RESERVED = frozenset(key.replace('_', '') for key in {
    'user_id', 'owner_id', 'refresh', 'cache_allowed',
    'context', 'conversation_id', 'run_id', 'session_id', 'browser_session_id', 'execution_token',
    'capability', 'capabilities', 'visibility', 'private_context', 'run_only_web', 'actor',
})


def _contains_context(annotation):
    return annotation is ToolContext or any(_contains_context(arg) for arg in get_args(annotation))


def agent_tool(*, label: str, capability: str, visibility='private', name=None,
               timeout_seconds=120, cache: CachePolicy | None = None, cache_guard=None, keywords=(), namespace=''):
    """Compile only business parameters into the model schema. Registration is separate."""
    def decorate(fn):
        tool_name = fn.__name__ if name is None else name
        if cache_guard is not None and (visibility != 'public' or cache is None
                                        or not inspect.iscoroutinefunction(cache_guard)):
            raise ValueError(f'{tool_name}: cache guard requires a cached public tool and async validator')
        hints = get_type_hints(fn, include_extras=True)
        if not inspect.iscoroutinefunction(fn) or hints.get('return') not in (str, ToolResult, str | ToolResult):
            raise ValueError(f'{tool_name}: expected async function returning str or ToolResult')
        fields = {}
        injected = False
        for key, param in inspect.signature(fn).parameters.items():
            if param.kind not in (param.POSITIONAL_OR_KEYWORD, param.KEYWORD_ONLY) or key not in hints:
                raise ValueError(f'{tool_name}: expected typed keyword parameter {key}')
            if key == 'context' and hints[key] is ToolContext and param.default is inspect.Parameter.empty:
                injected = True
                continue
            if key.replace('_', '').lower() in _RESERVED or key.startswith('_') or _contains_context(hints[key]):
                raise ValueError(f'{tool_name}: reserved parameter {key}')
            fields[key] = (hints[key], ... if param.default is inspect.Parameter.empty else param.default)
        if injected != (visibility == 'private'):
            raise ValueError(f'{tool_name}: only private tools require context: ToolContext')
        args = create_model(tool_name + '_args', __base__=ToolArgs, **fields)
        if any(field.alias or field.validation_alias or field.serialization_alias for field in args.model_fields.values()):
            raise ValueError(f'{tool_name}: argument aliases are not supported')
        args.model_json_schema()
        return AgentTool(tool_name, label, capability, visibility, timeout_seconds, cache,
                         inspect.getdoc(fn) or label, args, fn, cache_guard, keywords, namespace)
    return decorate
