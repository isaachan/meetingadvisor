"""Desktop notification feed projected from outbox replies and bot notifications.

CONTRACT_ADVISOR_API §8.7 (v2.26): read-only, owner-scoped, server-rendered
plain text. No new table: events are projected dynamically with keyset cursors.
"""
import json
import re

FIRST_WINDOW_S = 60.0
RETENTION_S = 600.0
POPUP_MAX_AGE_S = 60.0
DEFAULT_LIMIT = 50
MAX_LIMIT = 100
MAX_TEXT_CHARS = 4000

_LINK = re.compile(r'\[([^\]]+)\]\(([^)]+)\)')
_HEADING = re.compile(r'^[ \t]{0,3}#{1,6}[ \t]+', re.M)
_QUOTE = re.compile(r'^[ \t]{0,3}>[ \t]?', re.M)
_BOLD = re.compile(r'\*\*(.+?)\*\*', re.S)
_CODE = re.compile(r'`([^`\n]+)`')


class CursorError(ValueError):
    pass


def encode_cursor(created_ns, event_id):
    return f'{created_ns}:{event_id}'


def parse_cursor(value):
    """Return ``(created_ns, event_id)`` or None; raise CursorError if bad."""
    if value is None:
        return None
    if not isinstance(value, str) or ':' not in value:
        raise CursorError('malformed cursor')
    prefix, event_id = value.split(':', 1)
    if not prefix.isdigit() or not event_id:
        raise CursorError('malformed cursor')
    return int(prefix), event_id


def parse_limit(value):
    if value is None:
        return DEFAULT_LIMIT
    try:
        limit = int(value)
    except (TypeError, ValueError):
        raise CursorError('limit must be an integer') from None
    if not 1 <= limit <= MAX_LIMIT:
        raise CursorError(f'limit must be 1..{MAX_LIMIT}')
    return limit


def category_for(kind):
    if kind == 'reply':
        return 'reply'
    if kind.startswith('session.'):
        return 'status'
    if kind.startswith('auto_online.') or kind == 'authorization.notice':
        return 'notice'
    if kind.startswith('subscription.'):
        return 'subscription'
    if kind.startswith('operation.'):
        return 'operation'
    return 'notice'


def popup_allowed(kind, created_at, now, *, phase=None):
    if now - created_at > POPUP_MAX_AGE_S:
        return False
    if kind == 'reply':
        return phase == 'running'
    if kind.startswith(('subscription.', 'operation.')):
        return False
    return kind.startswith(('session.', 'auto_online.')) or kind == 'authorization.notice'


def truncate_text(text):
    if len(text) <= MAX_TEXT_CHARS:
        return text
    return text[:MAX_TEXT_CHARS - 1] + '…'


def markdown_to_text(content):
    """Deterministic plain-text fallback for reply-md-v1 (no client renderer)."""
    text = content or ''
    text = _LINK.sub(lambda m: m.group(1) if m.group(1) == m.group(2)
                     else f'{m.group(1)}（{m.group(2)}）', text)
    text = _HEADING.sub('', text)
    text = _QUOTE.sub('', text)
    text = _BOLD.sub(r'\1', text)
    text = _CODE.sub(r'\1', text)
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()


def _meeting_label(title, meeting_no):
    title = title.strip() if isinstance(title, str) else ''
    meeting_no = meeting_no.strip() if isinstance(meeting_no, str) else ''
    if title and meeting_no:
        return f'《{title}》（会议号 {meeting_no}）'
    if title:
        return f'《{title}》'
    if meeting_no:
        return f'会议 {meeting_no}'
    return '会议'


def _payload_dict(raw):
    if isinstance(raw, dict):
        return raw
    try:
        value = json.loads(raw or '{}')
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _first_text(*values):
    for value in values:
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ''


def _session_text(kind, payload, label):
    phase = kind.split('.', 1)[1]
    reason = _first_text(payload.get('reason'))
    if phase == 'waiting':
        return f'{label}：等待进入目标会议，确认绑定后开始服务。'
    if phase == 'running':
        if reason == 'meeting_bound':
            return f'{label}：已确认目标会议，开始服务。'
        return f'{label}：已开始服务。'
    if phase == 'paused':
        return f'{label}：已暂停，等待负责人回会。'
    if phase == 'draining':
        return f'{label}：正在停止并收尾。'
    if phase == 'ended':
        reason_text = {
            'meeting_ended': '会议已结束',
            'idle_timeout': '长时间没有收到音频',
            'drain_deadline': '收尾到达时限',
            'manual': '已按请求停止',
            'owner_presence': '负责人离会或回会',
        }.get(reason, '')
        suffix = f'（{reason_text}）' if reason_text else ''
        return f'{label}：会参谋已停止{suffix}。'
    return f'{label}：状态更新为 {phase}。'


def _auto_online_text(kind, payload, label):
    previous = _first_text(payload.get('previous_title')) or '原会议'
    if kind == 'auto_online.switch_failed':
        return f'已结束「{previous}」，{label}未能上线，请查看状态并重新上线或切换到手动模式。'
    if kind == 'auto_online.switched':
        return f'已结束「{previous}」，开始在{label}辅助。'
    return f'已自动上线{label}，客户端连接后开始服务。'


def _binding_mismatch_text(payload, label):
    alternatives = payload.get('alternatives')
    labels = []
    if isinstance(alternatives, list):
        for item in alternatives:
            if not isinstance(item, dict):
                continue
            name = _first_text(item.get('title')) or _first_text(item.get('meeting_no'))
            if name:
                labels.append(f'「{name}」')
    current = '、'.join(labels) if labels else '其他会议'
    return f'你选择上线的是{label}，当前参加的是{current}，尚未开始转录。'


def _subscription_text(kind, payload, label):
    state = kind.split('.', 1)[1]
    if state == 'requested':
        who = _first_text(payload.get('subscriber_display'),
                          payload.get('subscriber_open_id')) or '订阅者'
        return f'{who} 申请接收{label}的回答。'
    text = _first_text(payload.get('text'))
    if text:
        return text
    return {
        'approved': '订阅已获同意，之后会收到会参谋的回答。',
        'denied': '订阅申请未获同意。',
        'owner_revoked': '订阅已被会议负责人取消。',
        'expired': '订阅申请已过期，如仍需要请重新申请。',
        'subscriber_cancelled': '已取消订阅。',
    }.get(state, f'订阅状态更新为 {state}。')


def _operation_text(kind, payload):
    state = kind.split('.', 1)[1]
    action = _first_text(payload.get('action')) or '操作'
    if state == 'succeeded':
        return f'操作 {action} 已完成。'
    error = payload.get('error')
    if isinstance(error, dict):
        code = _first_text(error.get('code'))
    else:
        code = _first_text(error)
    if state == 'authorization_required':
        return f'操作 {action} 需要重新授权。'
    return f"操作 {action} 未成功{('（' + code + '）') if code else ''}。"


def render_notification(kind, raw_payload, *, session_title='', session_meeting_no=''):
    """Render one notification to plain display text and meeting identifiers."""
    payload = _payload_dict(raw_payload)
    title = _first_text(payload.get('title'), session_title)
    meeting_no = _first_text(payload.get('meeting_no'), session_meeting_no)
    label = _meeting_label(title, meeting_no)
    if kind.startswith('session.'):
        if kind == 'session.binding_mismatch':
            text = _binding_mismatch_text(payload, label)
        else:
            text = _session_text(kind, payload, label)
    elif kind.startswith('auto_online.'):
        text = _auto_online_text(kind, payload, label)
    elif kind == 'authorization.notice':
        text = _first_text(payload.get('text')) or '需要重新授权，请打开飞书会话查看授权链接。'
    elif kind.startswith('subscription.'):
        text = _subscription_text(kind, payload, label)
    elif kind.startswith('operation.'):
        text = _operation_text(kind, payload)
    else:
        text = _first_text(payload.get('text')) or f'会参谋通知：{kind}'
    return {
        'text': truncate_text(text),
        'title': title or None,
        'meeting_no': meeting_no or None,
    }


def build_notifications(reply_rows, notice_rows, *, after=None, limit=DEFAULT_LIMIT, now=0.0):
    """Merge both sources into ordered feed items after ``(ns, id)`` cursor."""
    items = []
    for row in reply_rows:
        created_ns = int(row['created_ns'])
        event_id = row['uuid']
        text = truncate_text(markdown_to_text(row.get('content') or ''))
        created_at = created_ns / 1_000_000_000
        items.append({
            'id': event_id,
            'kind': 'reply',
            'category': 'reply',
            'title': row.get('title') or None,
            'meeting_no': row.get('meeting_no') or None,
            'session_id': row.get('session_id'),
            'text': text,
            'created_at': created_at,
            'popup': popup_allowed('reply', created_at, now, phase=row.get('phase')),
            'cursor': encode_cursor(created_ns, event_id),
            '_sort': (created_ns, event_id),
        })
    for row in notice_rows:
        created_at = float(row['created_at'])
        created_ns = int(round(created_at * 1_000_000_000))
        event_id = row['uuid']
        kind = row.get('kind') or ''
        rendered = render_notification(
            kind, row.get('payload'),
            session_title=row.get('session_title') or '',
            session_meeting_no=row.get('session_meeting_no') or '')
        items.append({
            'id': event_id,
            'kind': kind,
            'category': category_for(kind),
            'title': rendered['title'],
            'meeting_no': rendered['meeting_no'],
            'session_id': row.get('session_id'),
            'text': rendered['text'],
            'created_at': created_at,
            'popup': popup_allowed(kind, created_at, now, phase=row.get('session_phase')),
            'cursor': encode_cursor(created_ns, event_id),
            '_sort': (created_ns, event_id),
        })
    items.sort(key=lambda item: item['_sort'])
    if after is not None:
        items = [item for item in items if item['_sort'] > after]
    page = items[:limit]
    for item in page:
        item.pop('_sort', None)
    return page
