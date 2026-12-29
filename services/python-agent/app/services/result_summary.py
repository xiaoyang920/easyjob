"""Navigation hints for public search chunks. Never mutate an evidence object."""
import asyncio
import hashlib
import json
import logging
import re

from app.config import settings
from app.rpc.blog_client import public_read
from app.services.run_history import public_result
from app.utils.context_budget import (ContextBudgetExceeded, ensure_request_budget,
                                      input_budget, json_text, message_tokens)

log = logging.getLogger(__name__)
HINTS = '_chunk_hints'
MAX_EXTRA_TOKENS = 600
READ_HINT = (
    '目录路径与摘要只供定位，不是证据。按目录的 read_tool 回读，批量入口将定位参数放进 requests 数组，'
    '只传 source_task_id=该目录的 task_id 和 citation_id=该片段的 id。'
    '不要同时传 query、queries 或 section_id。')


def mode(conversation_id):
    if not settings.CONTEXT_RESULT_SUMMARY_ENABLED:
        return 'off'
    group = settings.CONTEXT_RESULT_SUMMARY_MODE
    if group == 'experiment' and conversation_id:
        bucket = hashlib.sha256(str(conversation_id).encode()).digest()[0] % 3
        return ('off', 'path', 'summary')[bucket]
    return group if group in ('path', 'summary') else 'off'


def excerpt(text, path, limit):
    fence = None
    first = ''
    for line in text[:4096].splitlines():
        line = line.strip()
        if line.startswith(('```', '~~~')):
            if not fence:
                fence = line[:3]
            elif line.startswith(fence):
                fence = None
            continue
        if fence or not line or line.startswith(('#', '|', '<', '!', '[')):
            continue
        for sentence in re.split(r'(?<=[。！？!?])|(?<=\.)\s+', line):
            sentence = sentence.strip()
            if (not 6 <= len(sentence) <= limit or sentence in path
                    or re.search(r'https?://|\[|\]|`', sentence)):
                continue
            if any(word in sentence for word in path):
                return sentence
            first = first or sentence
    return first


def chunk_hints(source, include_summary=True):
    if (source.get('kind') != 'search' or source.get('retrieval_target') != 'knowledge'
            or not public_result(source) or source.get('source_context') or source.get('previous_run_id')):
        return {}
    bodies = source.get('citation_contents') or {}
    hints, remaining = {}, 100
    citations = source.get('citations') or []
    if not isinstance(bodies, dict) or len({str(c.get('id')) for c in citations}) != len(citations):
        return {}
    for citation in citations:
        cid = str(citation.get('id') or '')
        body = bodies.get(cid)
        if (not cid or not citation.get('articleId') or not citation.get('sourceHash')
                or not isinstance(body, str) or not body[:4096].strip()):
            continue
        raw = citation.get('sectionPath')
        path = []
        if isinstance(raw, list):
            path = [p.strip()[:64] for p in raw if isinstance(p, str) and p.strip()
                    and p.strip() != citation.get('title')][-4:]
        hint = {'sectionPath': path} if path else {}
        if include_summary and remaining >= 6:
            sentence = excerpt(body, path, min(60, remaining))
            if sentence:
                hint['summary'] = sentence
                remaining -= len(sentence)
        if hint:
            hints[cid] = hint
    return hints


def baseline(entry):
    """Also strip pre-existing optional fields on old snapshots or rollback."""
    clean = {k: v for k, v in entry.items() if k not in (HINTS, 'summary')}
    for field in ('citations', 'sections'):
        if clean.get(field):
            clean[field] = [{k: v for k, v in item.items() if k not in ('summary', 'sectionPath')}
                            for item in clean[field]]
    return clean


async def verify_history(index):
    """A missing public row means revoked. RPC failure falls back to plain directories."""
    ids = {str(c['articleId']) for entry in index.values() if entry.get(HINTS)
           for c in entry.get('citations', []) if c.get('articleId')}
    if not ids:
        return {tid: baseline(entry) for tid, entry in index.items()}
    try:
        async with asyncio.timeout(0.8):
            rows = await public_read('published_versions', ids=sorted(ids))
        versions = {str(row['article_id']): row['source_hash'] for row in rows}
    except Exception as error:
        log.warning('Directory metadata unavailable: %s', type(error).__name__)
        return {tid: baseline(entry) for tid, entry in index.items()}

    def current(entry):
        for citation in entry.get('citations', []):
            if citation.get('articleId') and (not citation.get('sourceHash') or
                    versions.get(str(citation['articleId'])) != citation['sourceHash']):
                return False
        return True

    return {tid: entry for tid, entry in index.items() if not entry.get(HINTS) or current(entry)}


def additions(payload, state, group):
    """Order paths before excerpts. Match by directory and version, never by ID alone."""
    seen = set()
    question = state.get('user_message', '')
    options = []
    for field in ('successful_tasks', 'public_source_index'):
        for tid, entry in payload.get(field, {}).items():
            if entry.get('content_scope') != 'index_only':
                continue
            if field == 'public_source_index':
                hints = state['public_source_index'][tid].get(HINTS, {})
            else:
                hints = chunk_hints(state['task_results'][tid], group == 'summary')
            if not isinstance(hints, dict):
                continue
            for c in entry.get('citations', []):
                cid = str(c['id'])
                key = (entry.get('source_version'), cid)
                hint = hints.get(cid)
                if (not c.get('articleId') or not c.get('sourceHash') or key in seen
                        or not isinstance(hint, dict) or not isinstance(hint.get('summary', ''), str)
                        or not isinstance(hint.get('sectionPath', []), list)
                        or not all(isinstance(word, str) for word in hint.get('sectionPath', []))):
                    continue
                seen.add(key)
                relevant = any(word in question for word in hint.get('sectionPath', []))
                for name in ('sectionPath', 'summary') if group == 'summary' else ('sectionPath',):
                    if hint.get(name):
                        options.append((name == 'summary', not relevant, c, name, hint[name]))
    return sorted(options, key=lambda item: item[:2])


def enrich(rendered, state, schemas, base_tokens, group):
    """Fit optional fields after history selection. Only easyjob_runtime changes."""
    limit = min(MAX_EXTRA_TOKENS, input_budget() - base_tokens)
    if limit <= 0:
        return rendered
    messages = rendered.messages.copy()
    idx = next(i for i in reversed(range(len(messages))) if messages[i].name == 'easyjob_runtime')
    original = messages[idx]
    payload = json.loads(original.content)
    options = additions(payload, state, group)
    if not options:
        return rendered
    payload['directory_read_hint'] = READ_HINT
    # Binary search a prefix using the actual serialized message, including escaping.
    low, high = 0, len(options)
    ceiling = message_tokens(original) + limit
    while low < high:
        mid = (low + high + 1) // 2
        for i, (_, _, citation, key, value) in enumerate(options):
            if i < mid:
                citation[key] = value
            else:
                citation.pop(key, None)
        candidate = original.model_copy(update={'content': json_text(payload)})
        if message_tokens(candidate) <= ceiling:
            messages[idx] = candidate
            low = mid
        else:
            high = mid - 1
    if not low:
        return rendered
    try:
        if ensure_request_budget(messages, schemas) > base_tokens + limit:
            return rendered
    except ContextBudgetExceeded:
        return rendered
    return type(rendered)(messages, json.loads(messages[idx].content)['successful_tasks'])
