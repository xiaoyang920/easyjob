"""Count real model usage without retaining prompts, replies or credentials."""
from time import perf_counter
import asyncio
from langchain_core.callbacks import AsyncCallbackHandler
from app.config import GEMINI_PROVIDERS, active_llm_provider, settings
from app.utils.token_utils import count_tokens
from app.utils.context_budget import request_tokens


class RunTokenBudgetExceeded(RuntimeError):
    pass


class RunMetrics(AsyncCallbackHandler):
    raise_error = True
    def __init__(self, previous=None, persist=None):
        self.previous = previous or {}
        self.started = perf_counter()
        self.calls = set()
        self.finished = set()
        self.usage = {}
        self.models = set(self.previous.get('models') or [])
        self.errors = set()
        self.reservations = {}
        self.context_views = list(self.previous.get('context_views') or [])[-63:]
        self.context_builds = list(self.previous.get('context_builds') or [])[-63:]
        self.estimates = {}
        self.calibration = []
        self.persist = persist
        self.persist_lock = asyncio.Lock()
        self.charged = int(self.previous.get('budget_charged_tokens') or
                           self.previous.get('measured_input_tokens', 0) + self.previous.get('measured_output_tokens', 0))

    async def checkpoint(self):
        if self.persist:
            # Store the reservation before starting the model, so an immediate
            # process crash cannot resume with an uncharged in-flight call.
            async with self.persist_lock:
                await asyncio.wait_for(self.persist(self.snapshot()), 5)

    def reserve(self, key, input_tokens, kwargs):
        if key in self.reservations or key in self.finished: return
        params = kwargs.get('invocation_params') or {}
        output = (params.get('max_tokens') or params.get('max_completion_tokens')
                  or params.get('max_output_tokens') or settings.WORKER_OUTPUT_MAX_TOKENS)
        reservation = input_tokens + int(output) + 32
        if self.charged + sum(self.reservations.values()) + reservation > settings.RUN_TOTAL_TOKEN_BUDGET:
            raise RunTokenBudgetExceeded('本次运行累计 Token 预算不足，请缩小任务范围后重试')
        self.reservations[key] = reservation

    async def on_chat_model_start(self, serialized, messages, *, run_id, **kwargs):
        # Use the same image-aware accounting as context admission. Serializing
        # content as text would tokenize the Base64 transport payload and reject
        # ordinary image follow-ups as if they had spent hundreds of thousands.
        metadata = kwargs.get('metadata') or {}
        params = kwargs.get('invocation_params') or {}
        schemas = params.get('tools') or ()
        input_tokens = sum(request_tokens(batch, schemas) for batch in messages)
        if active_llm_provider() in GEMINI_PROVIDERS:
            projection = metadata.get('context_usage') or {}
            budgeted = projection.get('total_tokens')
            if type(budgeted) is int:
                input_tokens = max(input_tokens, budgeted)
        self.reserve(str(run_id), input_tokens, kwargs)
        self.calls.add(str(run_id))
        self.estimates[str(run_id)] = {'call_id': str(run_id), 'estimated_input_tokens': input_tokens,
            'estimator': 'cl100k_base:v1', 'model': params.get('model') or params.get('model_name') or settings.ACTIVE_LLM_MODEL,
            'image_count': sum(isinstance(part, dict) and part.get('type') == 'image_url'
                for batch in messages for message in batch for part in
                (message.content if isinstance(message.content, list) else [])), 'schema_count': len(schemas)}
        if type(metadata.get('deferred_schema_count')) is int:
            self.estimates[str(run_id)]['deferred_schema_count'] = metadata['deferred_schema_count']
        if metadata.get('tool_protocol') in ('direct', 'discovery', 'responses'):
            # Record only fixed labels and flags, never the pilot account or tool arguments.
            self.estimates[str(run_id)]['tool_protocol'] = metadata['tool_protocol']
            for flag in ('batch_read_only', 'editor_patch', 'tool_namespaces'):
                if type(metadata.get(flag)) is bool:
                    self.estimates[str(run_id)][flag] = metadata[flag]
        if isinstance(metadata.get('context_build'), dict):
            allowed = ('token_requests', 'token_encodes', 'token_cache_hits', 'result_hashes', 'prepare_ms', 'cache_entries')
            self.context_builds = [*self.context_builds, {'round': metadata.get('context_round'),
                **{k: v for k, v in metadata['context_build'].items() if k in allowed and type(v) in (int, float)}}][-64:]
        if isinstance(metadata.get('context_usage'), dict):
            usage = {key: value for key, value in metadata['context_usage'].items()
                     if key in ('system', 'history', 'tool_results', 'memory', 'task_state',
                        'current_and_images', 'other_and_schemas', 'total_tokens',
                        'omitted_tool_results', 'omitted_messages', 'unloaded_history')
                     and isinstance(value, int)}
            from app.services.context_usage import context_usage
            window = context_usage({**usage, 'window': metadata.get('context_window')})
            self.context_views = [*self.context_views, {'round': metadata.get('context_round'), **usage,
                                                       'window': window}][-64:]
        await self.checkpoint()

    async def on_llm_start(self, serialized, prompts, *, run_id, **kwargs):
        estimated = count_tokens('\n'.join(prompts))
        self.reserve(str(run_id), estimated, kwargs)
        params = kwargs.get('invocation_params') or {}
        self.estimates[str(run_id)] = {'call_id': str(run_id), 'estimated_input_tokens': estimated,
            'estimator': 'cl100k_base:v1', 'model': params.get('model') or settings.ACTIVE_LLM_MODEL,
            'image_count': 0, 'schema_count': 0}
        self.calls.add(str(run_id))
        await self.checkpoint()

    async def on_llm_end(self, response, *, run_id, **kwargs):
        key = str(run_id)
        if key in self.finished:
            return
        self.finished.add(key)
        self.calls.add(key)
        if model := (response.llm_output or {}).get('model_name'):
            self.models.add(model)
        usage = (response.llm_output or {}).get('token_usage') or {}
        if not usage:
            for group in response.generations:
                for generation in group:
                    usage = getattr(getattr(generation, 'message', None), 'usage_metadata', None) or {}
                    if usage:
                        break
        input_tokens = usage.get('input_tokens', usage.get('prompt_tokens'))
        output_tokens = usage.get('output_tokens', usage.get('completion_tokens'))
        estimate = self.estimates.pop(key, None)
        if estimate:
            if active_llm_provider() in GEMINI_PROVIDERS and not (response.llm_output or {}).get('model_name'):
                self.models.add(estimate['model'])
            self.calibration.append({**estimate, 'actual_input_tokens': input_tokens if type(input_tokens) is int else None,
                'status': 'measured' if type(input_tokens) is int else 'missing',
                'model': (response.llm_output or {}).get('model_name') or estimate['model']})
            self.calibration = self.calibration[-128:]
        if isinstance(input_tokens, int) and isinstance(output_tokens, int):
            self.usage[key] = (input_tokens, output_tokens)
            self.charged += input_tokens + output_tokens
            self.reservations.pop(key, None)
        else:
            self.charged += self.reservations.pop(key, 0)
        await self.checkpoint()

    async def on_llm_error(self, error, *, run_id, **kwargs):
        # Provider failures may still have incurred usage; conservatively charge the reservation.
        key = str(run_id)
        if key in self.finished: return
        self.calls.add(key)
        self.errors.add(key)
        self.finished.add(key)
        if estimate := self.estimates.pop(key, None):
            self.calibration.append({**estimate, 'actual_input_tokens': None, 'status': 'failed'})
            self.calibration = self.calibration[-128:]
        self.charged += self.reservations.pop(key, 0)
        await self.checkpoint()

    def snapshot(self):
        previous = self.previous
        calls = previous.get('llm_calls', 0) + len(self.calls)
        measured = previous.get('measured_llm_calls', 0) + len(self.usage)
        complete = calls > 0 and measured == calls
        input_measured = previous.get('measured_input_tokens', 0) + sum(v[0] for v in self.usage.values())
        output_measured = previous.get('measured_output_tokens', 0) + sum(v[1] for v in self.usage.values())
        return {'llm_calls': calls, 'models': sorted(self.models), 'measured_llm_calls': measured, 'token_usage_complete': complete,
                'context_views': self.context_views,
                'context_builds': self.context_builds,
                'token_calibration': [*(previous.get('token_calibration') or []), *self.calibration][-128:],
                'failed_llm_calls': previous.get('failed_llm_calls', 0) + len(self.errors),
                'budget_charged_tokens': self.charged + sum(self.reservations.values()),
                'budget_limit_tokens': settings.RUN_TOTAL_TOKEN_BUDGET,
                'input_tokens': input_measured if complete else None,
                'output_tokens': output_measured if complete else None,
                'measured_input_tokens': input_measured, 'measured_output_tokens': output_measured,
                'active_duration_ms': previous.get('active_duration_ms', 0) + round((perf_counter() - self.started) * 1000),
                'scope': 'agent_graph_llm; includes native image input; excludes embedding, rerank, background jobs and human approval wait'}


def metrics_from(config):
    callbacks = (config or {}).get('callbacks') or []
    for callback in getattr(callbacks, 'handlers', callbacks):
        if isinstance(callback, RunMetrics):
            return callback.snapshot()
    return None
