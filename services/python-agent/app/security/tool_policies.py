"""Server-owned allowlist for registered read tools, independent of model schemas."""
from dataclasses import dataclass
import re
from types import MappingProxyType
from typing import Callable

from app.config import settings
from app.security.delegation import current_identity
from app.services.capability_switches import capability_switches


def _authenticated(state):
    uid = state.get('user_id')
    if not capability_switches.is_enabled('private_tools', settings.PRIVATE_TOOLS_ENABLED) or type(uid) is not int or uid <= 0:
        return False
    identity = current_identity.get()
    # A service key or persisted user_id alone cannot prove the user's identity.
    return identity is not None and type(identity.get('user_id')) is int and identity['user_id'] == uid


def authenticated_account(state):
    user = current_identity.get()
    return (_authenticated(state)
            and isinstance(user.get('sid'), str) and re.fullmatch('[a-f0-9]{64}', user['sid']) is not None
            and type(user.get('version')) is int and user['version'] >= 0)


def _conversation(state):
    cid = state.get('conversation_id')
    return _authenticated(state) and type(cid) is int and cid > 0


async def _require_owner(context):
    from app.services.conversation import ConversationService
    await ConversationService().require_owner(context.conversation_id, context.user_id)


@dataclass(frozen=True)
class ReadPolicy:
    visibility: str
    allowed: Callable
    authorize: Callable | None = None


READ_POLICIES = MappingProxyType({
    'platform_read': ReadPolicy('public', lambda state: True),
    'web_search': ReadPolicy('run_only', lambda state: capability_switches.is_enabled('web_search', settings.AGENT_WEB_SEARCH_ENABLED)),
    'conversation_read': ReadPolicy('private', _conversation, _require_owner),
    'favorites_read': ReadPolicy('private', lambda state: capability_switches.is_enabled('favorites_read', settings.FAVORITES_ENABLED) and authenticated_account(state)),
    'order_read': ReadPolicy('private', lambda state: capability_switches.is_enabled('order_read', settings.ORDERS_ENABLED) and authenticated_account(state)),
    'coin_read': ReadPolicy('private', lambda state: capability_switches.is_enabled('coin_read', settings.COINS_ENABLED) and authenticated_account(state)),
    'notification_read': ReadPolicy('private', lambda state: capability_switches.is_enabled('notification_read', settings.NOTIFICATIONS_ENABLED) and authenticated_account(state)),
    'decoration_read': ReadPolicy('private', lambda state: capability_switches.is_enabled('decoration_read', True) and authenticated_account(state)),
    'own_private_read': ReadPolicy('private', _authenticated),
})
