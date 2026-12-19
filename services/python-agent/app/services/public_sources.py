"""Conversation-scoped public result directory. Load bodies only on readback."""
from datetime import datetime, timedelta, timezone
import hashlib
import json

from app.clients.mysql_client import db
from app.config import settings
from app.services.context_projection import result_directory
from app.services import result_summary
from app.services.result_access import RESULT_READ_TOOLS, result_version
from app.services.run_history import _database_time_as_utc, decode, instant, public_result


DIRECTORY_LIMIT = 8
SOURCE_TTL = timedelta(days=1)


def source_entry(task_id, result, observed_at, *, backfill=False):
    if (not isinstance(result, dict) or not public_result(result) or result.get('source_context')
            or result.get('tool_name') in RESULT_READ_TOOLS or result.get('result_reads')
            or not result.get('result')):
        return None
    if result.get('previous_run_id') and (not backfill or not result.get('source_run_updated_at')):
        return None
    if result.get('source_run_updated_at'):
        try:
            observed_at = instant(result['source_run_updated_at'])
        except (TypeError, ValueError):
            return None
    citations = result.get('citations') or []
    if any(c.get('articleId') and not c.get('sourceHash') for c in citations):
        return None
    version = result_version(result)
    # Use source and chunk identity instead of model-generated citation numbering.
    coverage = set()
    for citation in citations:
        if article := citation.get('articleId'):
            coverage.add(('article', str(article), str(citation.get('chunkIndex', '')), str(citation.get('sectionPath') or '')))
        elif url := citation.get('url'):
            coverage.add(('web', url))
    identity = [result.get('retrieval_target') or 'knowledge', sorted(coverage)] if (
        coverage and result['kind'] == 'search') else [result.get('tool_name') or result['kind'], version]
    key = hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()
    directory = result_directory('history_' + key[:32], {**result, 'source_version': version}, 0)
    directory.pop('retrieval_report', None)
    directory.pop('result_tokens', None)
    directory['instruction'] = directory['instruction'][:160]
    if len(directory.get('sections', ())) > 8:
        directory['sections'] = directory['sections'][:8]
        directory['more_sections'] = True
    directory['citations'] = [
        {field: c[field] for field in ('id', 'title', 'articleId', 'sourceHash', 'url') if field in c}
        for c in citations
    ]
    if settings.CONTEXT_RESULT_SUMMARY_ENABLED:
        hints = result_summary.chunk_hints(result, settings.CONTEXT_RESULT_SUMMARY_MODE != 'path')
        if hints:
            directory[result_summary.HINTS] = hints
    time_sensitive = (result['kind'] == 'tool' or result.get('tool_name') in ('web_search', 'read_webpage')
                      or any(c.get('url') and not c.get('articleId') for c in citations))
    return {'tid': task_id, 'key': key, 'observed_at': observed_at,
            'expires_at': observed_at + SOURCE_TTL if time_sensitive else None, 'version': version,
            'directory': json.dumps(directory, ensure_ascii=False), 'result': json.dumps(result, ensure_ascii=False)}


# The timestamp comparison is evaluated before run_id and task_id are replaced.
# Replaying the same task keeps its original position and expiry.
UPSERT = '''INSERT INTO agent_public_source
    (conversation_id,user_id,source_key,run_id,task_id,observed_at,expires_at,source_version,directory_json,result_json)
    VALUES (:cid,:uid,:key,:rid,:tid,:observed_at,:expires_at,:version,:directory,:result)
    ON DUPLICATE KEY UPDATE
    observed_at=IF(run_id=VALUES(run_id) AND task_id=VALUES(task_id),observed_at,GREATEST(observed_at,VALUES(observed_at))),
    expires_at=IF(observed_at=VALUES(observed_at),VALUES(expires_at),expires_at),
    source_version=IF(observed_at=VALUES(observed_at),VALUES(source_version),source_version),
    directory_json=IF(observed_at=VALUES(observed_at),VALUES(directory_json),directory_json),
    result_json=IF(observed_at=VALUES(observed_at),VALUES(result_json),result_json),
    run_id=IF(observed_at=VALUES(observed_at),VALUES(run_id),run_id),
    task_id=IF(observed_at=VALUES(observed_at),VALUES(task_id),task_id)'''


class PublicSources:
    def __init__(self, database=db):
        self.db = database

    async def record(self, run_id, token, results):
        acquired = datetime.now(timezone.utc).replace(tzinfo=None)
        entries = [entry for tid, result in results.items() if (entry := source_entry(tid, result, acquired))]
        if not entries:
            return
        async with self.db.transaction():
            run = await self.db.fetch_one('''SELECT conversation_id,user_id FROM agent_run
                WHERE run_id=:rid AND execution_token=:token AND status='running'
                    AND deadline>UTC_TIMESTAMP(6) AND executor_lease_until>UTC_TIMESTAMP(6) FOR UPDATE''',
                {'rid': run_id, 'token': token})
            if run:
                identity = {'cid': run._mapping['conversation_id'], 'uid': run._mapping['user_id'], 'rid': run_id}
                await self.db.execute_many(UPSERT, [identity | entry for entry in entries])

    async def directory(self, cid, uid, current_run):
        rows = await self.db.fetch_all('''SELECT s.source_key,s.run_id,s.task_id,s.observed_at,s.directory_json
            FROM agent_public_source s JOIN ai_conversation c ON c.conversation_id=s.conversation_id
            WHERE s.conversation_id=:cid AND s.user_id=:uid AND c.user_id=:uid AND c.status=1
                AND s.run_id<>:rid AND (s.expires_at IS NULL OR s.expires_at>UTC_TIMESTAMP(6))
            ORDER BY s.observed_at DESC,s.source_key ASC LIMIT :limit''',
            {'cid': cid, 'uid': uid, 'rid': current_run, 'limit': DIRECTORY_LIMIT})
        result = {}
        for row in rows:
            item = row._mapping
            stored = decode(item['directory_json'])
            directory = result_summary.baseline(stored)
            if result_summary.mode(cid) != 'off' and stored.get(result_summary.HINTS):
                directory[result_summary.HINTS] = stored[result_summary.HINTS]
            result[directory['task_id']] = {**directory, 'directory_key': item['source_key'],
                'original_task_id': item.get('task_id'), 'previous_run_id': item['run_id'],
                'source_run_updated_at': instant(item['observed_at']).isoformat() + 'Z'}
        return result

    async def load(self, cid, uid, directories):
        if not directories:
            return {}
        key_params = {f'key{i}': ref['directory_key'] for i, ref in enumerate(directories.values())}
        keys = ','.join(f':{name}' for name in key_params)
        rows = await self.db.fetch_all(f'''SELECT s.source_key,s.run_id,s.source_version,s.result_json
            FROM agent_public_source s JOIN ai_conversation c ON c.conversation_id=s.conversation_id
            WHERE s.conversation_id=:cid AND s.user_id=:uid AND c.user_id=:uid AND c.status=1
                AND s.source_key IN ({keys}) AND (s.expires_at IS NULL OR s.expires_at>UTC_TIMESTAMP(6))''',
            {'cid': cid, 'uid': uid, **key_params})
        by_key = {row._mapping['source_key']: row._mapping for row in rows}
        loaded = {}
        for tid, ref in directories.items():
            row = by_key.get(ref['directory_key'])
            if (not row or row['source_version'] != ref['source_version']
                    or row['run_id'] != ref['previous_run_id']):
                raise ValueError('公共资料已更新或过期，请重新获取原资料。')
            result = decode(row['result_json'])
            if not public_result(result) or result_version(result) != ref['source_version']:
                raise ValueError('公共资料版本或访问范围已变化，请重新获取原资料。')
            loaded[tid] = {**result, 'task_id': tid, 'previous_run_id': ref['previous_run_id'],
                           'source_run_updated_at': ref['source_run_updated_at'], 'depends_on': []}
        return loaded


async def backfill_public_sources(database):
    """Index previously stored public results in resumable, bounded batches."""
    after = ''
    while True:
        rows = await database.fetch_all(f'''SELECT r.run_id,r.conversation_id,r.user_id,
            {_database_time_as_utc('r.created_at')} AS observed_at,
            JSON_EXTRACT(r.result_json,'$.progress.results') AS results
            FROM agent_run r JOIN ai_conversation c ON c.conversation_id=r.conversation_id
            WHERE r.run_id>:after AND c.user_id=r.user_id AND c.status=1
            ORDER BY r.run_id LIMIT 100''', {'after': after})
        if not rows:
            return
        runs = {row._mapping['run_id']: dict(row._mapping) for row in rows}
        after = rows[-1]._mapping['run_id']
        run_params = {f'run{i}': rid for i, rid in enumerate(runs)}
        keys = ','.join(f':{key}' for key in run_params)
        artifacts = await database.fetch_all(f'''SELECT run_id,task_id,result_json FROM agent_task_artifact
            WHERE run_id IN ({keys})''', run_params)
        for run in runs.values():
            results = decode(run['results'])
            run['results'] = results if isinstance(results, dict) else {}
        for row in artifacts:
            item = row._mapping
            runs[item['run_id']]['results'][item['task_id']] = decode(item['result_json'])
        for rid, run in runs.items():
            identity = {'cid': run['conversation_id'], 'uid': run['user_id'], 'rid': rid}
            entries = [identity | entry for tid, result in run['results'].items()
                       if (entry := source_entry(tid, result, instant(run['observed_at']), backfill=True))]
            if entries:
                await database.execute_many(UPSERT, entries)


public_sources = PublicSources()
