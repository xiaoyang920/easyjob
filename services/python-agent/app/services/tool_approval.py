"""Checkpoint approval and durable dispatch for registered external writes."""
import json

from langgraph.types import interrupt

from app.services.run_repository import digest, run_repository

KIND = 'tool_approval'


def write_failure(code, message):
    return {'status': 'tool_error', 'result': message, 'tool_failure': {'code': code, 'message': message}}


UNKNOWN = write_failure('WRITE_RESULT_UNKNOWN', '远程操作结果未确认。请在目标服务检查后再决定是否重新发起。')
REJECTED = write_failure('WRITE_REJECTED', '用户拒绝了这次外部操作，请勿再次发起。')


class ApprovalPreview(Exception):
    """Stop a validated connector at its normal dispatch gate, before any write."""
    def __init__(self, payload):
        super().__init__('approval preview')
        self.payload = payload


def batch_payload(items):
    rid = items[0]['runId']
    ids = [item['approvalId'] for item in items]
    if not 1 <= len(ids) <= 8 or len(set(ids)) != len(ids) or any(item['runId'] != rid for item in items):
        raise ValueError('审批操作重复或超过上限')
    return {'kind': KIND, 'runId': rid, 'approvalId': digest([rid, 'batch', ids]), 'items': items}


def validate_decisions(payload, action, decisions):
    ids = {item['approvalId'] for item in payload['items']}
    if (action != 'decide' or not ids or not isinstance(decisions, dict) or set(decisions) != ids
            or any(value not in ('approve', 'reject') for value in decisions.values())):
        raise ValueError('请逐项确认或拒绝本批全部操作')


async def approved_write(context, *, name, label, arguments, binding, target, dispatch,
                         repository=run_repository, pass_approval_id=False):
    rid, token = context['run_id'], context['execution_token']
    approval_id = digest([rid, context['user_id'], name, arguments, binding])
    values = {'rid': rid, 'path': f'$.tool_write_{approval_id}'}

    async def receipt():
        prior = await repository.db.fetch_val(
            'SELECT JSON_EXTRACT(result_json,:path) FROM agent_run WHERE run_id=:rid', values)
        return json.loads(prior) if isinstance(prior, (str, bytes)) else prior

    payload = {
        'kind': KIND, 'approvalId': approval_id, 'runId': rid,
        'toolLabel': label, 'targetLabel': target, 'operation': name, 'arguments': arguments,
    }
    if context.get('approval_preview'):
        raise ApprovalPreview(payload)
    if prior := await receipt():
        return prior
    decision = context['approval_decision'] if 'approval_decision' in context else interrupt(payload)
    if not isinstance(decision, dict) or decision.get('approvalId') != approval_id or decision.get('runId') != rid:
        raise PermissionError('操作审批与检查点不一致')
    action = decision.get('action')
    if action not in ('approve', 'reject'):
        raise PermissionError('缺少有效操作审批')

    pending = UNKNOWN if action == 'approve' else REJECTED
    async with repository.checkpoint_writer(rid, token):
        await repository.assert_executor(rid, token)
        if prior := await receipt():
            return prior
        await repository.db.execute(
            'UPDATE agent_run SET result_json=JSON_SET(COALESCE(result_json,JSON_OBJECT()),'
            ':path,CAST(:result AS JSON)) WHERE run_id=:rid',
            {**values, 'result': json.dumps(pending, ensure_ascii=False)})

    if action == 'reject':
        return REJECTED
    outcome = await dispatch(approval_id) if pass_approval_id else await dispatch()
    await repository.db.execute(
        'UPDATE agent_run SET result_json=JSON_SET(result_json,:path,CAST(:result AS JSON)) '
        'WHERE run_id=:rid AND JSON_EXTRACT(result_json,:path) IS NOT NULL',
        {**values, 'result': json.dumps(outcome, ensure_ascii=False)})
    return outcome
