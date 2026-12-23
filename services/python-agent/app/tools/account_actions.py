"""Account mutations. Only the dedicated approval node can dispatch a mutation."""
from dataclasses import dataclass
from hashlib import sha256
import json

from pydantic import Field, model_validator

from app.config import settings
from app.models.tool_args import BlogId, ToolArgs
from app.rpc import blog_client
from app.security.tool_policies import authenticated_account
from app.services.tool_approval import UNKNOWN, approved_write, write_failure


class Favorite(ToolArgs):
    article_id: BlogId
    active: bool = Field(description='收藏为 true，取消收藏为 false')


class Follow(ToolArgs):
    author_id: BlogId
    active: bool = Field(description='关注为 true，取消关注为 false')


class ReadNotice(ToolArgs):
    notification_id: BlogId = Field(description='要标为已读的一条通知编号')


class Profile(ToolArgs):
    nickname: str | None = Field(default=None, min_length=2, max_length=20)
    introduction: str | None = Field(default=None, max_length=500)
    school: str | None = Field(default=None, max_length=100)
    notice: str | None = Field(default=None, max_length=500)

    @model_validator(mode='after')
    def has_change(self):
        if not self.model_dump(exclude_none=True):
            raise ValueError('至少指定一项资料')
        return self


class Wear(ToolArgs):
    slot: str = Field(pattern=r'^[a-zA-Z][a-zA-Z0-9]{0,39}$')
    artwork_id: str | None = Field(pattern=r'^art:[a-f0-9]{24}$', description='使用已拥有作品的编号，明确摘下时传 null')


@dataclass(frozen=True)
class Action:
    label: str
    args: type[ToolArgs]
    policy: str
    keywords: tuple[str, ...]


ACTIONS = {
    'set_favorite': Action('收藏或取消收藏文章', Favorite, 'favorites_write', ('收藏', '书签', 'favorite', 'bookmark')),
    'set_follow': Action('关注或取消关注用户', Follow, 'follow_write', ('关注', '取关', 'follow')),
    'mark_notification_read': Action('标记一条通知为已读', ReadNotice, 'notification_write', ('已读', '标记', 'mark as read')),
    'update_profile': Action('修改个人资料', Profile, 'profile_write', ('资料', '简介', '昵称', '学校', '公告', 'profile')),
    'wear_decoration': Action('佩戴或摘下已有装扮', Wear, 'decoration_write', ('戴', '装扮', '挂件', '换上', '摘下', '气泡', '图标包')),
}
FIELDS = {'article_id': '文章编号', 'author_id': '用户编号', 'notification_id': '通知编号',
          'nickname': '昵称', 'introduction': '简介', 'school': '学校', 'notice': '空间公告',
          'slot': '装扮部位', 'artwork_id': '作品编号'}


def allowed(state, action):
    return (settings.ACCOUNT_WRITES_ENABLED and state.get('native_full') and state.get('run_id')
            and action.policy not in state.get('restricted_capabilities', ())
            and authenticated_account(state)
            and {'favorites_write': settings.FAVORITES_ENABLED, 'notification_write': settings.NOTIFICATIONS_ENABLED,
                 'follow_write': True, 'profile_write': True, 'decoration_write': True}.get(action.policy, False))


def schemas(state):
    return [{'name': name, 'description': action.label + '。仅在用户明确要求变更时单独调用，先查明目标编号，需确认后执行。',
             'parameters': action.args.model_json_schema()}
            for name, action in ACTIONS.items() if allowed(state, action)]


def validate(state, call):
    spec = ACTIONS[call['name']]
    if not allowed(state, spec):
        raise PermissionError('账号操作未开放或登录状态已改变')
    parsed = spec.args.model_validate(call['args'])
    if isinstance(parsed, Follow) and parsed.author_id == state['user_id']:
        raise ValueError('无法关注自己')
    return parsed.model_dump(exclude_none=isinstance(parsed, Profile))


async def execute(state, call):
    name = call['name']
    spec = ACTIONS[name]
    args = validate(state, call)
    body = json.dumps([name, args], sort_keys=True, separators=(',', ':'), ensure_ascii=False)
    fingerprint = sha256(body.encode()).hexdigest()
    label = spec.label
    if name == 'set_favorite':
        label = '收藏文章' if args['active'] else '取消收藏文章'
    if name == 'set_follow':
        label = '关注用户' if args['active'] else '取消关注用户'
    if name == 'wear_decoration':
        label = '佩戴装扮' if args['artwork_id'] else '摘下装扮'
    preview = {FIELDS[k]: ('摘下' if v is None else '清空' if v == '' else str(v))
               for k, v in args.items() if k != 'active'}

    async def dispatch(approval_id):
        if not allowed(state, spec):
            return write_failure('WRITE_DENIED', '当前账号无权执行此操作。')
        try:
            result = await blog_client.apply_approved_action(state, approval_id, body)
        except blog_client.ServiceError as exc:
            if exc.status >= 500:
                return UNKNOWN
            return write_failure('WRITE_DENIED', '操作未执行，请检查目标、权限及登录状态。')
        if result != {'applied': True}:
            return UNKNOWN
        return {'status': 'succeeded', 'result': f'已完成「{label}」。'}

    return await approved_write(state, name='account.' + name, label=label, arguments=preview,
                                binding=fingerprint, target='当前登录的 EasyJob 账号',
                                pass_approval_id=True, dispatch=dispatch)
