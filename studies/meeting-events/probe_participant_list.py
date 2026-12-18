"""Read-only participant_list permission experiment; credentials stay in memory."""

import argparse
from datetime import datetime, timezone
import json
import os
import sys
import time
from urllib import error, parse, request

from poll import API
from poll_user import SCOPE, authorize_credentials, network_diagnostic


TARGET = '/vc/v1/participant_list'
MAX_BODY = 2_097_152
DEVICE_FIELDS = ('user_id', 'device', 'app_version', 'join_time', 'leave_time')


class ProbeError(RuntimeError):
    def __init__(self, endpoint, http_status, response):
        super().__init__('Feishu request failed')
        self.endpoint = endpoint
        self.http_status = http_status
        self.response = response


def emit(phase, *, secrets=(), **payload):
    text = json.dumps({'observed_at': datetime.now(timezone.utc).isoformat(),
                       'phase': phase, **payload}, ensure_ascii=False)
    for secret in secrets:
        if secret:
            # Replace encoded strings too, including credentials echoed in an error.
            text = text.replace(json.dumps(secret, ensure_ascii=False)[1:-1], '<redacted>')
    print(text, flush=True)


def fetch(endpoint, token, query=None, *, body=None):
    url = API + endpoint
    if query:
        url += '?' + parse.urlencode(query)
    headers = {'Accept': 'application/json'}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers['Content-Type'] = 'application/json; charset=utf-8'
    req = request.Request(url, data=data, headers=headers)
    try:
        response = request.urlopen(req, timeout=15)
    except error.HTTPError as exc:
        response = exc  # Permission evidence also lives in non-2xx responses.
    except (error.URLError, OSError) as exc:
        raise RuntimeError(f'{endpoint}: transport error ({network_diagnostic(exc)})') from None
    try:
        with response:
            status = response.code
            raw = response.read(MAX_BODY + 1)
            request_id = response.headers.get('X-Tt-Logid') or response.headers.get('X-Request-Id')
    except OSError as exc:
        raise RuntimeError(f'{endpoint}: response read failed ({type(exc).__name__})') from None
    try:
        result = json.loads(raw) if len(raw) <= MAX_BODY else None
    except (ValueError, UnicodeDecodeError):
        result = None
    if not isinstance(result, dict):
        raise ProbeError(endpoint, status, {'diagnostic': 'invalid_or_oversized_json',
                                           'request_id': request_id})
    if request_id:
        result.setdefault('probe_request_id', request_id)
    if not 200 <= status < 300 or result.get('code') != 0:
        raise ProbeError(endpoint, status, result)
    return status, result


def resolve_start(meeting_no, token):
    endpoint = '/vc/v1/bots/user_active_meeting'
    _, result = fetch(endpoint, token)
    meetings = (result.get('data') or {}).get('meetings')
    if not isinstance(meetings, list):
        raise RuntimeError('user_active_meeting missing meetings; use --start-time to bypass')
    ids = list(dict.fromkeys(str(row['meeting_id']) for row in meetings
                            if isinstance(row, dict) and row.get('meeting_id')
                            and str(row.get('meeting_no')) == meeting_no))
    if len(ids) != 1:
        raise RuntimeError('需本人正在参加唯一一场同号会议，或用 --start-time 跳过辅助查询')
    _, result = fetch('/vc/v1/meetings/' + parse.quote(ids[0], safe=''), token)
    meeting = (result.get('data') or {}).get('meeting') or {}
    if str(meeting.get('meeting_no')) != meeting_no or meeting.get('status') != 2:
        raise RuntimeError('辅助查询未确认指定会议正在进行；可用 --start-time 直接验证目标接口')
    start = meeting.get('start_time')
    if isinstance(start, str) and start.isdecimal():
        start = int(start)
    if type(start) is not int or start <= 0:
        raise RuntimeError('会议详情缺少开始时间；请提供 --start-time')
    return start


def probe(token, query, *, max_pages=20, dump=False, secrets=(), sample_context=None):
    sample_context = sample_context or {}
    rows, seen = 0, set()
    for page in range(1, max_pages + 1):
        status, result = fetch(TARGET, token, query)
        data = result.get('data')
        if not isinstance(data, dict):
            raise RuntimeError('participant_list 返回 code=0，但缺少有效 data')
        people = data.get('participants')
        if not isinstance(people, list) or any(not isinstance(row, dict) for row in people):
            raise RuntimeError('participant_list 返回 code=0，但缺少有效 participants 列表')
        rows += len(people)
        emit('participant_list', secrets=secrets, **sample_context,
             endpoint=TARGET, http_status=status,
             api_code=result['code'], page=page, api_access_confirmed=True,
             participant_count=len(people),
             participants=[{key: row[key] for key in DEVICE_FIELDS if key in row}
                           for row in people],
             **({'response': result} if dump else {}))
        if not data.get('has_more'):
            emit('verdict', **sample_context, complete=True,
                 api_access_confirmed=True, participant_count=rows,
                 note='仅证明当前身份与授权组合可访问；空列表不能证明设备字段可用')
            return 0
        cursor = data.get('page_token')
        if not isinstance(cursor, str) or not cursor or cursor in seen:
            raise RuntimeError('分页标记缺失或重复；已成功页面不足以证明结果完整')
        seen.add(cursor)
        query = {**query, 'page_token': cursor}
    emit('verdict', **sample_context, complete=False,
         api_access_confirmed=True, participant_count=rows,
         note='达到 --max-pages；结果不完整')
    return 1


def denial_kind(exc):
    code = exc.response.get('code')
    if code in (99991672, 99991679):
        return 'scope_or_identity_denied'
    if code == 121005:
        return 'management_or_resource_denied'
    if exc.http_status == 401:
        return 'credential_rejected'
    return 'request_failed'  # Parameter errors, not found and outages prove no permission rule.


def main():
    parser = argparse.ArgumentParser(description='验证 participant_list 的用户/应用身份权限（只读）')
    parser.add_argument('meeting_no', help='9 位会议号')
    parser.add_argument('--identity', choices=('user', 'tenant'), default='user')
    parser.add_argument('--scope', action='append', help='OAuth 请求 scope，可重复；默认仅 meetingevent:read')
    parser.add_argument('--label', default='', help='实验标签，如 ordinary-user / meeting-admin（人工标注）')
    parser.add_argument('--start-time', type=int, help='真实会议开始时间，Unix 秒；跳过其他 VC 查询')
    parser.add_argument('--end-time', type=int, help='Unix 秒；进行中默认当前时间，已结束会议必填')
    parser.add_argument('--status', choices=('ongoing', 'ended'), default='ongoing')
    parser.add_argument('--user-id', help='只查询此 open_id；不请求 employee_id 权限')
    parser.add_argument('--port', type=int, default=8767)
    parser.add_argument('--max-pages', type=int, default=20)
    parser.add_argument('--dump', action='store_true', help='打印完整目标响应（可能含联系方式和 IP）')
    args = parser.parse_args()
    if len(args.meeting_no) != 9 or not args.meeting_no.isascii() or not args.meeting_no.isdecimal():
        parser.error('meeting_no 须为 9 位数字')
    if not 1024 <= args.port <= 65535 or args.max_pages < 1:
        parser.error('--port 须在 1024..65535；--max-pages 须 >= 1')
    if args.status == 'ended' and (args.start_time is None or args.end_time is None):
        parser.error('已结束会议须提供 --start-time 和 --end-time')
    if args.identity == 'tenant' and (args.start_time is None or args.scope):
        parser.error('tenant 身份须提供 --start-time，且不可用 --scope 改变应用权限')
    token_env = 'FEISHU_USER_ACCESS_TOKEN' if args.identity == 'user' else 'FEISHU_TENANT_ACCESS_TOKEN'
    token = os.getenv(token_env)
    app_id, app_secret = os.getenv('BOT_APP_ID'), os.getenv('BOT_APP_SECRET')
    if not token and (not app_id or not app_secret):
        parser.error(f'请设置 {token_env}，或设置 BOT_APP_ID 和 BOT_APP_SECRET')
    if token and args.scope:
        parser.error('外部 token 的 scope 无法由 --scope 修改；请取消该变量后走 OAuth')
    end = args.end_time if args.end_time is not None else int(time.time())
    if args.start_time is not None and not 0 < args.start_time <= end <= int(time.time()):
        parser.error('须满足 0 < start-time <= end-time <= 当前时间')
    if args.start_time is not None and end - args.start_time > 86400:
        parser.error('查询时间跨度不得超过一天')
    scope = ' '.join(args.scope or [SCOPE])
    granted = None
    source = 'external_token_scopes_unknown' if token else 'oauth' if args.identity == 'user' else 'app'
    secrets = tuple(value for value in (token, app_secret) if value)
    try:
        if not token and args.identity == 'user':
            credential = authorize_credentials(app_id, app_secret, args.port, scope=scope)
            token, granted = credential['access_token'], credential['granted_scopes']
        elif not token:
            _, credential = fetch('/auth/v3/tenant_access_token/internal', None,
                                  body={'app_id': app_id, 'app_secret': app_secret})
            token = credential.get('tenant_access_token')
        if not isinstance(token, str) or not token:
            raise RuntimeError('鉴权响应缺少 access token')
        secrets = (*secrets, token)
        emit('context', identity=args.identity, label=args.label, credential_source=source,
             requested_scopes=scope.split() if source == 'oauth' else None,
             granted_scopes=granted, role_verified=False)
        start = args.start_time if args.start_time is not None else resolve_start(args.meeting_no, token)
        end = args.end_time if args.end_time is not None else int(time.time())
        if not 0 < start <= end <= int(time.time()) or end - start > 86400:
            raise RuntimeError('查询时间范围无效；请指定准确的 --start-time / --end-time（跨度 <= 一天）')
        query = {'meeting_no': args.meeting_no, 'meeting_start_time': start,
                 'meeting_end_time': end, 'meeting_status': 1 if args.status == 'ongoing' else 2,
                 'user_id_type': 'open_id', 'page_size': 100}
        if args.user_id:
            query['user_id'] = args.user_id
        emit('request', secrets=secrets, endpoint=TARGET, query=query)
        return probe(token, query, max_pages=args.max_pages, dump=args.dump, secrets=secrets)
    except ProbeError as exc:
        emit('error', secrets=secrets, endpoint=exc.endpoint, http_status=exc.http_status,
             kind=denial_kind(exc), target_called=exc.endpoint == TARGET, response=exc.response,
             note='辅助接口失败不代表 participant_list 被拒；121005 也不能单独证明缺哪个 scope')
        return 1
    except (RuntimeError, OSError) as exc:
        emit('error', secrets=secrets, kind='experiment_incomplete', message=str(exc))
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == '__main__':
    raise SystemExit(main())
