"""Native model presentation and dispatch. Execution policies remain server-owned."""
from dataclasses import dataclass

from app.config import settings
from app.graph import native_responses
from app.graph.tool_selection import EXECUTE_TOOL, SEARCH_TOOLS, batch_reads, business_call, select_schemas
from app.tools.public_queries import BUSINESS_TOOLS


def pilot_features(user_id):
    """Snapshot at run creation only. Existing checkpoints default to the old protocol."""
    if type(user_id) is not int or user_id <= 0 or str(user_id) not in settings.TOOL_PILOT_USERS:
        return []
    return [name for name, enabled in (
        ('batch_read', settings.RESULT_READ_MODE == 'batch'),
        ('namespaces', settings.TOOL_NAMESPACES_ENABLED),
        ('editor_patch', settings.EDITOR_PATCH_ENABLED),
    ) if enabled]


def multi_edit(state):
    context = state.get('editor_context')
    return bool(context and not context.get('collaboration') and state.get('native_full')
                and 'editor_patch' in state.get('native_tool_features', ()))


@dataclass(frozen=True)
class ToolView:
    schemas: list[dict]
    direct: frozenset[str]
    deferred: dict[str, dict]
    responses: bool

    @property
    def protocol(self):
        if self.responses:
            return 'responses'
        return 'discovery' if self.deferred else 'direct'

    def normalize_response(self, response):
        if self.responses:
            search = native_responses.search_call(response)
            if search:
                return search
            if any(c['name'] == SEARCH_TOOLS for c in response.tool_calls):
                raise ValueError('Expected native tool_search_call')
        return response

    def bind_history(self, state, messages):
        # The Responses adapter converts a native search into SEARCH_TOOLS internally.
        # Only definitions actually replayed to this model are callable.
        if not self.responses:
            return messages, self.direct
        messages, loaded = native_responses.inputs(
            messages, self.deferred.values(), state.get('native_discovered_tools', ()))
        return messages, self.direct | loaded


def build_tool_view(state, allowed):
    schemas = select_schemas(state, allowed)
    direct = frozenset(schema['name'] for schema in schemas)
    deferred = {s['name']: s for s in allowed if s['name'] in BUSINESS_TOOLS and s['name'] not in direct}
    responses = SEARCH_TOOLS in direct and native_responses.supported()
    if responses:
        schemas = native_responses.tools(schemas)
        direct = direct - {EXECUTE_TOOL}
    return ToolView(schemas, direct, deferred, responses)


def resolve_read(state, call):
    """Preserve the wire call for its receipt. Only dispatch the validated internal name."""
    if call['name'] == EXECUTE_TOOL:
        return business_call(state, call)
    if call['name'] == 'read_task_result' and batch_reads(state):
        raise PermissionError('请改用 read_task_results，将定位参数放入 requests 数组。')
    return call
