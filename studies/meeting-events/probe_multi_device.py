"""Compare the two participant APIs with manual, same-account device changes.

Run with the repository .venv-local interpreter: presence evaluation imports
the actual advisor rule. Calls are sequential snapshots, not atomic reads.
"""

import argparse
import os
import sys
import time
from urllib import parse

from poll_user import SCOPE, active_ids, authorize_credentials
from probe_participant_list import ProbeError, denial_kind, emit, fetch, probe


SCOPES = SCOPE + ' vc:room:readonly'
PHASES = (('both_online', '同一账号的电脑和手机均保持在会'),
          ('phone_left', '仅让手机退出会议，电脑保持在会'),
          ('phone_rejoined', '让同一账号的手机重新入会，电脑继续在会'))


def details(meeting_id, meeting_no, token):
    endpoint = '/vc/v1/meetings/' + parse.quote(meeting_id, safe='')
    status, result = fetch(endpoint, token, {'with_participants': 'true',
                                           'user_id_type': 'open_id'})
    data = result.get('data')
    meeting = data.get('meeting') if isinstance(data, dict) else None
    if not isinstance(meeting, dict) or str(meeting.get('meeting_no')) != meeting_no:
        raise RuntimeError('会议详情缺失或会议号不匹配；停止实验')
    if meeting.get('status') != 2:
        raise RuntimeError('绑定的会议已不在进行中；停止实验，不切换到另一场会议')
    return status, result, meeting


def compare(meeting_no, token, *, samples=2, interval=3, dump=False, secrets=()):
    # Import the real rule rather than maintaining a second copy in studies.
    from advisor.meeting_observer import FeishuMeetingObserver

    _, result = fetch('/authen/v1/user_info', token)
    user = result.get('data')
    if not isinstance(user, dict) or not isinstance(user.get('open_id'), str) or not user['open_id']:
        raise RuntimeError('无法确认授权用户 open_id；停止实验')
    owner_ids = {user[key] for key in ('open_id', 'user_id', 'union_id')
                 if isinstance(user.get(key), str) and user[key]}
    meeting_ids = list(dict.fromkeys(active_ids(meeting_no, token)))
    if len(meeting_ids) != 1:
        raise RuntimeError('授权用户需正在参加唯一一场同号会议')
    meeting_id = meeting_ids[0]
    _, _, initial = details(meeting_id, meeting_no, token)
    start_value = initial.get('start_time')
    if isinstance(start_value, str) and start_value.isdecimal():
        start_value = int(start_value)
    if type(start_value) is not int or start_value <= 0:
        raise RuntimeError('缺少有效会议开始时间')
    start = start_value
    emit('binding', secrets=secrets, meeting_id=meeting_id, meeting_no=meeting_no,
         owner_ids=sorted(owner_ids), start_time=start,
         advisor_rule='advisor.meeting_observer.FeishuMeetingObserver._presence_evidence',
         note='按阶段先查 meetings，再查 participant_list；不是原子快照')
    print('仅操作登录同一账号的手机；电脑始终保持在会。每阶段先等状态稳定再按回车。',
          file=sys.stderr, flush=True)
    for experiment_phase, prompt in PHASES:
        input(f'{prompt}，准备好后按回车采样（Ctrl+C 退出）：')
        for sample in range(1, samples + 1):
            context = {'experiment_phase': experiment_phase, 'sample': sample,
                       'meeting_id': meeting_id}
            status, result, meeting = details(meeting_id, meeting_no, token)
            people = meeting.get('participants')
            emit('meeting_details', secrets=secrets, **context, http_status=status,
                 participants=people,
                 advisor_presence=FeishuMeetingObserver._presence_evidence(meeting, owner_ids),
                 **({'response': result} if dump else {}))
            end = int(time.time())
            if not 0 < start <= end or end - start > 86400:
                raise RuntimeError('会议查询时间跨度无效（须 <= 一天）；停止实验')
            query = {'meeting_no': meeting_no, 'meeting_start_time': start,
                     'meeting_end_time': end, 'meeting_status': 1,
                     'user_id_type': 'open_id', 'page_size': 100}
            emit('request', secrets=secrets, **context,
                 endpoint='/vc/v1/participant_list', query=query)
            if probe(token, query, dump=dump, secrets=secrets, sample_context=context):
                return 1
            if sample < samples:
                time.sleep(interval)
    emit('experiment_complete', meeting_id=meeting_id,
         note='比较各阶段 advisor_presence、参会列表和设备记录；勿将离会历史记录当作仍在线')
    return 0


def main():
    parser = argparse.ArgumentParser(description='同一账号电脑/手机参会：双接口分阶段对照（只读）')
    parser.add_argument('meeting_no', help='正在进行中的 9 位会议号')
    parser.add_argument('--port', type=int, default=8767)
    parser.add_argument('--samples', type=int, default=2, help='每阶段采样次数，默认 2')
    parser.add_argument('--interval', type=int, default=3, help='阶段内采样间隔秒数，默认 3')
    parser.add_argument('--dump', action='store_true', help='额外打印完整响应，可能含 IP 和联系方式')
    args = parser.parse_args()
    if len(args.meeting_no) != 9 or not args.meeting_no.isascii() or not args.meeting_no.isdecimal():
        parser.error('meeting_no 须为 9 位数字')
    if not 1024 <= args.port <= 65535 or args.samples < 1 or args.interval < 2:
        parser.error('--port 须在 1024..65535；--samples >= 1；--interval >= 2')
    token = os.getenv('FEISHU_USER_ACCESS_TOKEN')
    app_id, app_secret = os.getenv('BOT_APP_ID'), os.getenv('BOT_APP_SECRET')
    if not token and (not app_id or not app_secret):
        parser.error('请设置 BOT_APP_ID / BOT_APP_SECRET，或 FEISHU_USER_ACCESS_TOKEN')
    secrets = tuple(value for value in (token, app_secret) if value)
    try:
        granted = None
        if not token:
            credential = authorize_credentials(app_id, app_secret, args.port, scope=SCOPES)
            token, granted = credential['access_token'], credential['granted_scopes']
        secrets = (*secrets, token)
        emit('context', identity='user', granted_scopes=granted,
             requested_scopes=SCOPES.split() if granted is not None else None,
             note='外部 token 的实际 scope 未知' if granted is None else 'OAuth 实际授权')
        return compare(args.meeting_no, token, samples=args.samples, interval=args.interval,
                       dump=args.dump, secrets=secrets)
    except ProbeError as exc:
        emit('error', secrets=secrets, endpoint=exc.endpoint, http_status=exc.http_status,
             kind=denial_kind(exc), response=exc.response)
        return 1
    except (RuntimeError, OSError, EOFError, ImportError) as exc:
        emit('error', secrets=secrets, message=str(exc),
             hint='请用项目 .venv-local/bin/python 运行；实验未完成')
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == '__main__':
    raise SystemExit(main())
