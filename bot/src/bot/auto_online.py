"""Automatic mode presentation; advisor remains authoritative for admission."""
from .cards import action, navigation, view
from .render import escape_md, meeting_header

WRITES = {'set_auto_mode', 'restart_auto', 'switch_manual_join'}
STOP_CONFIRM_TEXT = '将停止会参谋，订阅者不再收到回答。本场不会再自动上线，可在状态卡中选择「重新上线」。'
UPCOMING_TEXT = '会议还未开始，开始后将自动上线'
REASONS = {
    'running': '已自动上线', 'session_active': '已有会参谋会话，请查看当前状态',
    'client_offline': '客户端离线，请打开 MeetingAdvisor 客户端',
    'missing_scope': '需重新授权飞书会议查询权限',
    'authorization_required': '需重新授权，请打开授权中心',
    'manual_mode': '当前为手动模式', 'discovering': '正在查找你参加的会议',
    'not_in_meeting': '尚未发现正在参加的会议',
    'not_host': '未确认你是本场即时会议的主持人',
    'not_organizer': '未确认你是本场会议的组织者',
    'meeting_too_large': '会议规模过大，暂不支持',
    'meeting_ambiguous': '候选不唯一，暂不上线',
    'outside_window': '尚未进入本场允许上线的时间窗口',
    'calendar_not_resolved': '尚未匹配到目标日历会议',
    'presence_unknown': '暂时无法确认在会状态',
    'auto_already_activated': '本场已结束自动会话，可选择重新上线',
    'paused': '已暂停，等待回会', 'auth_unavailable': '授权服务暂时不可用',
    'watcher_unavailable': '自动会议发现尚未启用',
    'auto_unavailable': '暂时无法核实目标会议，请稍后刷新',
}


def reason_text(reason):
    return REASONS.get(reason, '暂时未能自动上线，请稍后刷新状态')


def status(result):
    items, targets = [], []
    for session in result.get('sessions', []):
        if session.get('is_supervisor_session'):
            continue
        args = {'session_id': session['session_id']}
        buttons = [action('下线', 'end', args, danger=True, confirm_text=STOP_CONFIRM_TEXT)] \
            if session['phase'] in ('running', 'paused') else []
        items.append({'text': meeting_header(session.get('title'), session['meeting_no'])
                      + '\n会参谋：' + {'running': '运行中', 'paused': '已暂停',
                                      'draining': '正在结束'}.get(session['phase'], str(session['phase'])),
                      'actions': buttons})
        targets.append({'id': session['session_id'], 'label': session.get('title', ''),
                        'allowed': ['end'] if buttons else [], 'arguments': {'end': args}})
    for meeting in result.get('meetings', []):
        args = {key: meeting[key] for key in ('meeting_no', 'vc_meeting_id', 'instance_key')}
        buttons = [action('重新上线', 'restart_auto', args)] if meeting.get('can_restart') else []
        items.append({'text': meeting_header(meeting.get('title'), meeting['meeting_no'])
                      + '\n' + reason_text(result.get('reason') if meeting['reason'] == 'eligible'
                                            else meeting['reason']), 'actions': buttons})
        targets.append({'id': meeting['vc_meeting_id'], 'label': meeting.get('title', ''),
                        'allowed': ['restart_auto'] if buttons else [],
                        'arguments': {'restart_auto': args}})
    actions = [action('刷新状态', 'status'), *navigation()[::2]]
    if result.get('can_change_mode'):
        actions.append(action('切换到手动模式', 'set_auto_mode', {'enabled': False}))
    card = view('当前状态', '模式：自动\n' + reason_text(result.get('reason')),
                items=items, actions=actions)
    return card, {'items': targets}


def manual_join_card(result, arguments):
    if not result.get('can_change_mode'):
        return status(result)
    return view('当前为自动模式', '自动模式会在进入自己组织或主持的会议后自动上线。', actions=[
        action('切换到手动并上线', 'switch_manual_join', arguments), *navigation()]), {'items': []}


def activation_notice(kind, payload):
    if kind == 'auto_online.switch_failed':
        return view('自动切会失败', f'已结束「{escape_md(payload.get("previous_title", ""))}」，'
                    '新会议未能上线。请查看状态，按提示重新上线或切换到手动模式。')
    text = meeting_header(payload.get('title'), payload.get('meeting_no', ''))
    if kind == 'auto_online.switched':
        text = f'已结束「{escape_md(payload.get("previous_title", ""))}」，开始在 ' + text
    else:
        text = '已自动上线 ' + text
    text += '\n客户端连接后开始服务，请查看客户端连接状态。'
    return view('已自动上线' if kind == 'auto_online.created' else '已自动切换会议', text,
                actions=[action('下线', 'end', {'session_id': payload['session_id']},
                                danger=True, confirm_text=STOP_CONFIRM_TEXT), *navigation()[1:]])
