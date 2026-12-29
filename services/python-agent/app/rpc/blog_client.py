"""Pooled asynchronous client for Java's Dubbo Triple business service."""
import hashlib
import hmac
import time
import grpc
from app.config import settings
from app.services.trace_rpc import RpcClientTracingInterceptor
from .codec import decode
from .generated import easyjob_rpc_pb2 as pb, easyjob_rpc_pb2_grpc as api
from .peer_pool import PeerPool

_channel = None
_stub = None
def _peer(target):
    channel = grpc.aio.insecure_channel(
        target,
        options=[('grpc.enable_retries', 0),
                 ('grpc.max_receive_message_length', 8 * 1024 * 1024)],
        interceptors=[RpcClientTracingInterceptor()],
    )
    return channel, api.BlogRpcStub(channel)


pool = PeerPool(_peer)


class ServiceError(Exception):
    def __init__(self, status, message='内部业务调用失败'):
        super().__init__(message)
        self.status = status


def identity(user_id, *, service_only=False):
    if len(settings.AGENT_SERVICE_KEY.encode()) < 32 or user_id <= 0:
        raise ServiceError(503, '服务身份未配置')
    from app.services.logging_config import current_trace_id, normalize_trace
    from app.security.delegation import current_identity
    user=None if service_only else current_identity.get()
    if user and int(user['user_id'])!=user_id:raise ServiceError(403,'用户委托不匹配')
    return pb.Identity(user_id=user_id, service_key=settings.AGENT_SERVICE_KEY,
        trace_id=normalize_trace(current_trace_id()),auth_session_id=user['sid'] if user else '',auth_version=user['version'] if user else 0)


def client():
    global _channel, _stub
    if _channel is None:
        # No transparent retry: writes are retried only by their durable idempotency contract.
        _channel = grpc.aio.insecure_channel(
            settings.BLOG_RPC_TARGET,
            options=[('grpc.enable_retries', 0),
                     ('grpc.max_receive_message_length', 8 * 1024 * 1024)],
            interceptors=[RpcClientTracingInterceptor()],
        )
        _stub = api.BlogRpcStub(_channel)
    return _stub


async def close_client():
    global _channel, _stub, pool
    if _channel is not None:
        await _channel.close()
    _channel = _stub = None
    await pool.close()
    pool = PeerPool(_peer)


async def call(method, request):
    try:
        from .discovery import catalog
        if catalog.enabled:
            target = await catalog.target(request.identity.user_id)
            async with pool.lease(target, catalog.healthy_targets()) as stub:
                reply = await getattr(stub, method)(request, timeout=20)
        else:
            stub = client()
            reply = await getattr(stub, method)(request, timeout=20)
    except RuntimeError:
        raise ServiceError(503) from None
    except grpc.aio.AioRpcError as exc:
        status = 504 if exc.code() == grpc.StatusCode.DEADLINE_EXCEEDED else 503
        raise ServiceError(status) from None
    if reply.HasField('error'):
        raise ServiceError(reply.error.status, reply.error.message)
    if not reply.HasField('data'):
        raise ServiceError(502, '内部业务响应不完整')
    return decode(reply.data)


def _account(user_id):
    principal = identity(user_id)
    if not principal.auth_session_id:
        raise ServiceError(403, '缺少用户委托身份')
    return principal


async def list_orders(user_id, page, limit, category, state, order_id):
    return await call('ListOrders', pb.OrdersRequest(identity=_account(user_id), page=page, limit=limit,
                      category=category, state=state, order_id=order_id))


async def read_coins(user_id):
    return await call('ReadCoins', pb.CoinsRequest(identity=_account(user_id)))


async def list_decorations(user_id):
    return await call('ListDecorations', pb.CoinsRequest(identity=_account(user_id)))


async def apply_approved_action(state, approval_id, body):
    actor = _account(state['user_id'])
    expires = int(time.time()) + 30
    payload = '\n'.join(['account-v1', str(actor.user_id), actor.auth_session_id, str(actor.auth_version),
                        state['run_id'], state['execution_token'], approval_id, str(expires),
                        hashlib.sha256(body.encode()).hexdigest()])
    signature = hmac.digest(settings.AGENT_SERVICE_KEY.encode(), payload.encode(), 'sha256').hex()
    return await call('ApplyApprovedAction', pb.ApprovedAccountAction(
        identity=actor, run_id=state['run_id'], execution_token=state['execution_token'],
        approval_id=approval_id, body=body, expires=expires, signature=signature))


async def list_notifications(user_id, page, limit, unread_only, notification_type):
    return await call('ListNotifications', pb.NotificationsRequest(identity=_account(user_id), page=page,
                      limit=limit, unread_only=unread_only, notification_type=notification_type))


async def list_favorites(user_id, page, limit, hint=None):
    request = pb.FavoritesRequest(identity=_account(user_id), page=page, limit=limit)
    if hint is not None:
        request.cached_revision = hint['revision']
        request.cached_ids.extend(hint['ids'])
    return await call('ListFavorites', request)


async def list_drafts(user_id, keyword):
    return await call('ListDrafts', pb.DraftRequest(identity=identity(user_id), keyword=keyword))


async def read_draft(user_id, article_id):
    return await call('ReadDraft', pb.DraftRequest(identity=identity(user_id), article_id=article_id))


async def can_assist_selection(user_id, session_id, version, doc_hash):
    result = await call('ReadPublic', pb.BlogQuery(
        identity=identity(user_id), kind='collab_selection', name=str(session_id),
        cursor=version, names=[doc_hash]))
    return isinstance(result, dict) and result.get('allowed') is True


async def writing_metadata(user_id, ids):
    ids = list(ids)
    if not ids:
        return []
    if len(ids) > 128:
        raise ServiceError(400, '查询批次过大')
    # Unlike public_read, the authenticated owner is the authorization principal.
    return await call('ReadPublic', pb.BlogQuery(identity=identity(user_id), kind='writing_metadata', ids=[int(i) for i in ids]))


async def public_read(kind, *, ids=(), names=(), name='', target_id=0, page=1, limit=20):
    # These methods expose published, unrestricted blog data only. 1 is the service
    # routing key; target_id is data, never a private authorization principal.
    ids=list(ids)
    if len(ids)>128:
        raise ServiceError(400,'查询批次过大')
    if kind=='published' and len(ids)>4:
        rows=[]
        for offset in range(0,len(ids),4):
            rows.extend(await public_read(kind,ids=ids[offset:offset+4],limit=limit))
        return rows
    return await call('ReadPublic', pb.BlogQuery(identity=identity(1, service_only=True), kind=kind,
        ids=[int(i) for i in ids], names=names, name=name, target_id=int(target_id), page=page, limit=limit))


async def maintenance(kind, *, target_id=0, cursor=0, name='', expected=None):
    from .codec import encode
    return await call('Maintenance', pb.BlogQuery(identity=identity(1, service_only=True), kind=kind,
        target_id=target_id, cursor=cursor, name=name, expected=encode(expected or {}).object))


async def save_draft(user_id, body):
    request = pb.DraftRequest(identity=identity(user_id), article_id=int(body['articleId']),
        run_id=body['runId'], execution_token=body['executionToken'], title=body['title'],
        summary=body['summary'], markdown=body['markdown'], html=body['html'], draft_hash=body['draftHash'], save_permit=body.get('savePermit', ''))
    for key, field in [('baseDraftHash', 'base_draft_hash'), ('expectedRevisionId', 'expected_revision_id'),
                       ('expectedLockVersion', 'expected_lock_version')]:
        if body.get(key) is not None:
            setattr(request, field, body[key])
    return await call('SaveDraft', request)


async def draft_receipt(user_id, run_id):
    return await call('DraftReceipt', pb.DraftRequest(identity=identity(user_id),run_id=run_id))
