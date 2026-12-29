"""Stream Main answers after validating the controls and selected evidence."""
from contextvars import ContextVar
import json
import re
import time

from langchain_core.utils.json import parse_partial_json
from app.services.traced_chat_model import model_message_text


live_answer_controls = ContextVar('live_answer_controls', default=None)
REFERENCE_TAIL = re.compile(r'\[[a-z0-9_:]*\]?$')
# Stop before a complete site URL or a host still being streamed. Once the
# destination is known to be unrelated, its text can flow normally again.
PENDING_LINK = re.compile(
    r'(?:https?://|www\.|//|easyjob\.com)[a-z0-9.:-]*(?:/article/|(?:/[a-z]{0,7})?$)'
    r'|/article/', re.I)
TOOL_MARKUP = re.compile(r'<\s*/?\s*[|｜][|｜\s]*DSML', re.IGNORECASE)
TOOL_MARKUP_TAIL = re.compile(r'<\s*/?\s*(?:[|｜][|｜\s]*(?:D(?:S(?:M)?)?)?)?\Z', re.IGNORECASE)
NATIVE_ANSWER_NODES = {'native_main_node', 'native_answer_node'}


def has_tool_markup(text):
    if TOOL_MARKUP.search(text):
        return True
    tail = TOOL_MARKUP_TAIL.search(text)
    return bool(tail and re.search(r'[|｜]\s*D', tail[0], re.IGNORECASE))


def model_reply_interrupted(message):
    metadata = getattr(message, 'response_metadata', None) or {}
    if metadata.get('status') in ('incomplete', 'failed', 'cancelled'):
        return True
    reason = metadata.get('normalized_finish_reason') or metadata.get('finish_reason')
    return str(getattr(reason, 'value', reason)).lower() in {
        'length', 'max_tokens', 'content_filter', 'safety', 'recitation',
        'blocklist', 'prohibited_content', 'spii', 'insufficient_system_resource', 'aborted', 'refusal',
    }


# Explicit headers must be complete before the reply begins. Missing/defaulted
# headers are deliberately buffered: they could still arrive after reply.
DIRECT_HEADER = {
    'action': 'answer', 'evidence_assessment': None, 'artifacts': [],
    'answer_dependencies': [], 'reuse_previous_results': [], 'tool_call': None,
    'editor_edits': [],
    'draft_request': None, 'plan': None, 'delegation_reason': '',
    'memory_changes': [], 'constraint_overrides': [],
    'task_context_patch': None,
}


def can_stream_direct_answer(state):
    """Backend eligibility, independent of the model's requested action."""
    return (state.get('correction_count', 0) == 0
        and not any(state.get(key) for key in (
            'editor_edits', 'delivery_review', 'business_complete', 'pending_memory_changes', 'active_workers')))


class DirectAnswerStream:
    def __init__(self, min_interval=.12):
        self.calls = {}
        self.call_id = None
        self.text = ''
        self.sequence = 0
        self.started = False
        self.min_interval = min_interval
        self.sent_at = 0.
        self.controls = {}
        self.citations = []
        self.evidence_checked = False
        self.native_round = 0
        self.answer_round = None

    def consume(self, event):
        metadata = event.get('metadata') or {}
        node = metadata.get('langgraph_node')
        if node in NATIVE_ANSWER_NODES:
            if event.get('name') == node:
                kind = event.get('event')
                # A retry or evidence recovery can replace an earlier candidate.
                if kind == 'on_chain_start' or (kind == 'on_chain_end'
                        and (event.get('data', {}).get('output') or {}).get('main_action') != 'answer'):
                    return self.discard_native()
            if metadata.get('public_native_answer_stream') is True:
                return self.consume_native(event)
        if (metadata.get('langgraph_node') != 'main_agent'
                or metadata.get('public_answer_stream') is not True):
            return []
        kind, run_id = event.get('event'), event.get('run_id')
        if kind == 'on_chat_model_end':
            call = self.calls.pop((run_id, 0), None)
            return self.publish((run_id, 0), call, force=True) if call else []
        if kind != 'on_chat_model_stream':
            return []
        chunk = event.get('data', {}).get('chunk')
        events = []
        parts = getattr(chunk, 'tool_call_chunks', None) or []
        if name := metadata.get('public_answer_json_schema'):
            # Only the server-selected structured JSON call may use visible text.
            # A tool call or a missing control validator disables this path.
            key = (run_id, 0)
            if parts:
                self.calls.setdefault(key, {})['blocked'] = True
                return []
            if not (text := model_message_text(chunk)):
                return []
            if key not in self.calls:
                validator = self.controls.pop(metadata.get('context_round'), None)
                self.calls[key] = {'name': '', 'args': '', 'blocked': not validator, 'validator': validator}
            parts = [{'name': name if not self.calls[key]['blocked'] and not self.calls[key]['name'] else '',
                      'args': text, 'index': 0}]
        for part in parts:
            key = (run_id, part.get('index', 0))
            if key[1] != 0:
                continue
            if key not in self.calls:
                self.calls[key] = {'name': '', 'args': '', 'blocked': False,
                                   'validator': self.controls.pop(metadata.get('context_round'), None)}
            call = self.calls[key]
            if call['blocked']:
                continue
            call['name'] += part.get('name') or ''
            call['args'] += part.get('args') or ''
            if len(call['args']) > 200_000:
                call['blocked'] = True
                continue
            events.extend(self.publish(key, call))
        return events

    def consume_native(self, event):
        key = (event.get('run_id'), 0)
        data = event.get('data', {})
        if event.get('event') == 'on_chat_model_stream':
            chunk = data.get('chunk')
            if key not in self.calls:
                round_number = event['metadata'].get('context_round')
                self.calls[key] = {'text': '', 'checks': self.controls.pop(('native', round_number), None)}
            call = self.calls[key]
            if self.native_tool_output(chunk) or model_reply_interrupted(chunk):
                call['checks'] = None
                return self.discard_native(key)
            if call['checks'] is None:
                return []
            call['text'] += model_message_text(chunk)
            reply = call['text']
            if tail := REFERENCE_TAIL.search(reply):
                reply = reply[:tail.start()]
            force = False
        elif event.get('event') == 'on_chat_model_end':
            call = self.calls.pop(key, None)
            output = data.get('output')
            if self.native_tool_output(output) or model_reply_interrupted(output):
                return self.discard_native(key)
            if call is None:
                return []
            reply, force = call['text'], True
        else:
            return []
        if call['checks'] is None or self.call_id not in (None, key):
            return []
        if (has_tool_markup(reply) if force else TOOL_MARKUP.search(reply)):
            call['checks'] = None
            return self.discard_native(key)
        if not force and (tail := TOOL_MARKUP_TAIL.search(reply)):
            reply = reply[:tail.start()]
        citations, facts = call['checks']
        frames = self.publish_text(key, reply, citations, facts, force, native=True)
        if frames is None:
            call['checks'] = None
            return self.discard_native(key)
        return frames

    @staticmethod
    def native_tool_output(message):
        content = getattr(message, 'content', None)
        if isinstance(content, list) and any(isinstance(b, dict) and b.get('type') == 'tool_search_call' for b in content):
            return True
        return any(getattr(message, field, None) for field in ('tool_call_chunks', 'tool_calls', 'invalid_tool_calls'))

    def discard_native(self, key=None):
        if self.answer_round is None or (key is not None and key != self.call_id):
            return []
        frame = self.answer_frame(type='reset')
        self.call_id, self.text, self.sequence, self.started = None, '', 0, False
        self.answer_round = None
        self.citations = []
        self.evidence_checked = False
        return [frame]

    def publish(self, key, call, force=False):
        if call['blocked'] or call['name'] not in ('MainDecision', 'BrowserDecision') or key[1] != 0:
            return []
        if self.call_id is not None and key != self.call_id:
            return []  # Format-repair/retry calls may not replace live text.
        try:
            value = parse_partial_json(call['args'])
        except (ValueError, TypeError):
            return []
        if not isinstance(value, dict):
            return []
        reply_field = 'user_reply' if 'user_reply' in value else 'reply'
        if not isinstance(value.get(reply_field), str):
            return []
        if call['name'] == 'BrowserDecision':
            if (not call['validator'] or value.get('action') != 'answer' or 'tool_call' not in value
                    or value['tool_call'] is not None
                    or set(value) - {'action', 'tool_call', 'progress_note', 'user_reply'}
                    or list(value)[-1] != 'user_reply'):
                return []
        else:
            adjustable = {'evidence_assessment', 'answer_dependencies', 'reuse_previous_results'} if call['validator'] else set()
            if (any(field not in value or (field not in adjustable and value[field] != expected)
                    for field, expected in DIRECT_HEADER.items())
                    or (not call['validator'] and value.get('progress_note') not in (None, ''))
                    or set(value) - {'progress_note'} != {*DIRECT_HEADER, reply_field} or list(value)[-1] != reply_field):
                return []
        reply = value[reply_field]
        # Keep an unfinished reference out of the visible prefix. A trailing
        # closed reference waits for one more character to distinguish links.
        if not force and (tail := REFERENCE_TAIL.search(reply)):
            try:
                json.loads(call['args'])
            except ValueError:
                reply = reply[:tail.start()]
        if not reply.strip() or reply == self.text:
            return []
        from app.services.execution_facts import execution_facts
        if 'checked_controls' not in call:
            try:
                call['checked_controls'] = call['validator'](value) if call['validator'] else ([], execution_facts({}))
            except ValueError:
                call['blocked'] = True
                return []
        citations, facts = call['checked_controls']
        frames = self.publish_text(key, reply, citations, facts, force)
        if frames is None:
            call['blocked'] = True
        return frames or []

    def answer_frame(self, **fields):
        if self.answer_round is not None:
            fields['round'] = self.answer_round
        return fields

    def publish_text(self, key, reply, citations, facts, force, *, native=False):
        # Hold a possible article URL until the final, evidence-checked reply.
        # Never publish a guessed host while a URL is split across model chunks.
        if pending := PENDING_LINK.search(reply):
            if pending.start() <= len(self.text):
                return []
            reply = reply[:pending.start()]
        if not reply.strip() or reply == self.text:
            return []
        from app.graph.staged_runtime import invalid_references
        from app.services.execution_facts import execution_issues
        if invalid_references(reply, citations) or execution_issues(reply, facts):
            return None
        if not reply.startswith(self.text):
            return None
        now = time.monotonic()
        if self.started and not force and now - self.sent_at < self.min_interval:
            return []
        frames = []
        if not self.started:
            self.call_id, self.started = key, True
            self.citations = citations
            if native:
                self.native_round += 1
                self.answer_round = self.native_round
            frames.append(self.answer_frame(type='start', mode='direct'))
        frames.append(self.answer_frame(type='delta', seq=self.sequence, content=reply[len(self.text):]))
        self.text, self.sent_at = reply, now
        self.sequence += 1
        return frames

    def finish(self, text):
        """Keep the live sequence; never blank and retransmit an unchanged answer."""
        if not self.started:
            return []
        frames = []
        if text.startswith(self.text) and text != self.text:
            frames.append(self.answer_frame(type='delta', seq=self.sequence, content=text[len(self.text):]))
            self.sequence += 1
        frames.append(self.answer_frame(type='end', chunks=self.sequence))
        # __REPLY__ is still the authoritative settled message, including when
        # cancellation, contract failure, or storage failure prevents completion.
        return frames
