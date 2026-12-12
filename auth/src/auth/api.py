"""HTTP surface: internal API (localhost) + OAuth callback (via reverse proxy).

Implements CONTRACT_AUTH.md: POST /authorize/start, GET /credentials/{open_id}/token,
GET /oauth/callback, GET /healthz. No request logging: query strings carry
authorization codes and states.
"""

import json
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib import parse

from .constants import ADMIN_LOGIN_INTENT, CREDENTIALS_MANAGE_PATH, GUI_LOGIN_INTENT
from .errors import AuthError
from .service import AuthService

_ERROR_MAP = {
    'oauth_not_authorized': (404, 'not_authorized'),
    'oauth_reauthorization_required': (409, 'reauthorization_required'),
    'oauth_request_failed': (503, 'upstream_unavailable'),
    'oauth_busy': (503, 'busy'),
    'oauth_invalid_open_id': (400, 'bad_message'),
    'oauth_invalid_callback': (400, 'bad_message'),
    'oauth_unknown_state': (404, 'not_found'),
    'nsdp_invalid_token': (400, 'bad_message'),
    'nsdp_invalid_provider': (400, 'bad_message'),
}

_SUCCESS_PAGE = ('<!doctype html><meta charset="utf-8"><title>授权成功</title>'
                 '<p>授权成功。请回到飞书，重新发送刚才的指令{intent}。</p>')
_GUI_SUCCESS_PAGE = ('<!doctype html><meta charset="utf-8"><title>登录成功</title>'
                     '<p>登录成功。请回到会参谋客户端，它会自动继续。</p>')
_DENIED_PAGE = ('<!doctype html><meta charset="utf-8"><title>已取消</title>'
                '<p>已取消授权，未保存任何凭据。可回到飞书重新发起。</p>')
_INVALID_PAGE = ('<!doctype html><meta charset="utf-8"><title>链接无效</title>'
                 '<p>授权链接无效或已过期，请回到飞书重新发起。</p>')
_FAILED_PAGE = ('<!doctype html><meta charset="utf-8"><title>授权失败</title>'
                '<p>授权失败（阶段：{stage}）。请回到飞书重新发起。</p>')

_NSDP_APPLY_URL = 'https://nsdp.nioint.com/nsdp/access-tokens/'
_JIRA_APPLY_URL = ('https://jira.nioint.com/secure/ViewProfile.jspa?selectedTab='
                   'com.atlassian.pats.pats-plugin:jira-user-personal-access-tokens')

_MANAGE_STYLE = """
:root{--primary:oklch(60% 0.14 210);--bg:oklch(100% 0 0);--card:oklch(100% 0 0);
--muted-fg:oklch(52% 0.012 240);--border:oklch(92% 0.008 240);--fg:oklch(25% 0.01 240);
--success:oklch(65% 0.14 150);--error:oklch(60% 0.16 25)}
@media (prefers-color-scheme:dark){:root{--bg:oklch(18% 0.015 220);--card:oklch(22% 0.015 220);
--muted-fg:oklch(72% 0.012 220);--border:oklch(28% 0.02 220);--fg:oklch(95% 0.01 220)}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);line-height:1.55;
font-family:Inter,"PingFang SC","Microsoft YaHei",system-ui,-apple-system,sans-serif;
-webkit-font-smoothing:antialiased}
.wrap{max-width:760px;margin:0 auto;padding:40px 20px 64px}
.eyebrow{font-size:10px;font-weight:600;letter-spacing:.08em;color:var(--primary);margin:0 0 8px}
h1{font-size:28px;font-weight:600;margin:0 0 8px;letter-spacing:-.01em}
.lede{margin:0 0 28px;color:var(--muted-fg);font-size:14px;max-width:70ch}
.panel{border:1px solid var(--border);background:var(--card);border-radius:8px;
padding:20px;margin:0 0 16px}
.panel-head{display:flex;align-items:flex-start;justify-content:space-between;gap:16px;
margin-bottom:16px}
h2{font-size:15px;font-weight:600;margin:0 0 4px}
.hint{margin:0;font-size:12px;color:var(--muted-fg)}
.hint a{color:var(--primary);text-decoration:none}
.hint a:hover{text-decoration:underline}
.chip{font-size:10px;font-weight:600;letter-spacing:.06em;color:var(--primary);
background:oklch(60% 0.14 210/.15);border-radius:9999px;padding:3px 9px;white-space:nowrap}
.tags{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.status{font-size:10px;font-weight:600;letter-spacing:.06em;border-radius:9999px;
padding:3px 9px;white-space:nowrap}
.status.ok{color:var(--success);background:oklch(65% 0.14 150/.15)}
input[type=password]::placeholder{color:var(--fg);opacity:.55;letter-spacing:.1em}
.field{display:block;margin-bottom:14px}
.field span{display:block;font-size:11px;font-weight:600;letter-spacing:.04em;
color:var(--muted-fg);margin-bottom:6px}
input[type=password]{width:100%;height:38px;border:1px solid var(--border);border-radius:6px;
background:var(--bg);color:var(--fg);padding:0 12px;font-size:14px;font-family:inherit}
input[type=password]:focus{outline:none;border-color:var(--primary);
box-shadow:0 0 0 3px oklch(60% 0.14 210/.22)}
.actions{display:flex;justify-content:flex-end}
button.primary{background:var(--primary);color:#fff;border:0;border-radius:6px;height:38px;
padding:0 18px;font-size:13px;font-weight:600;cursor:pointer;font-family:inherit;
transition:filter .15s ease}
button.primary:hover{filter:brightness(1.06)}
button.primary:active{transform:scale(.98)}
button.primary:focus-visible{outline:none;box-shadow:0 0 0 3px oklch(60% 0.14 210/.35)}
.banner{display:flex;align-items:center;gap:8px;border-radius:6px;padding:10px 12px;
font-size:13px;margin:0 0 16px;border:1px solid transparent}
.banner.success{color:var(--success);background:oklch(65% 0.14 150/.14);
border-color:oklch(65% 0.14 150/.3)}
.banner.error{color:var(--error);background:oklch(60% 0.16 25/.14);
border-color:oklch(60% 0.16 25/.3)}
.foot{margin:24px 0 0;font-size:12px;color:var(--muted-fg)}
"""

_MANAGE_TEMPLATE = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>凭据管理</title><style>__STYLE__</style></head>
<body><main class="wrap">
<p class="eyebrow">会参谋</p>
<h1>凭据管理</h1>
<p class="lede">分别更新 NSDP token 与 Jira PAT。页面只保存你粘贴的内容，不会显示已保存的 token。</p>
<div id="banner-slot">__BANNER__</div>
<form id="form-nsdp" class="panel manage" data-provider="nsdp" method="post"
action="__PATH__?state=__STATE__" autocomplete="off">
<input type="hidden" name="provider" value="nsdp">
<div class="panel-head"><div>
<h2>NSDP token</h2>
<p class="hint">用于查询版本计划。没有 token？<a href="__NSDP_APPLY__" target="_blank" rel="noopener noreferrer">前往 NSDP 申请 ↗</a></p>
</div><div class="tags"><span class="chip">NSDP</span><span class="status ok" data-provider="nsdp" __NSDP_STATUS_HIDDEN__>✓ 已配置</span></div></div>
<label class="field"><span>NSDP token</span>
<input type="password" name="token" maxlength="512" required placeholder="__NSDP_PLACEHOLDER__" autocomplete="new-password"></label>
<div class="actions"><button type="submit" class="primary">保存 NSDP token</button></div>
</form>
<form id="form-jira" class="panel manage" data-provider="jira" method="post"
action="__PATH__?state=__STATE__" autocomplete="off">
<input type="hidden" name="provider" value="jira">
<div class="panel-head"><div>
<h2>Jira PAT</h2>
<p class="hint">用于查询 Jira。没有 PAT？<a href="__JIRA_APPLY__" target="_blank" rel="noopener noreferrer">前往 Jira 申请 ↗</a></p>
</div><div class="tags"><span class="chip">Jira</span><span class="status ok" data-provider="jira" __JIRA_STATUS_HIDDEN__>✓ 已配置</span></div></div>
<label class="field"><span>Jira Personal Access Token</span>
<input type="password" name="token" maxlength="512" required placeholder="__JIRA_PLACEHOLDER__" autocomplete="new-password"></label>
<div class="actions"><button type="submit" class="primary">保存 Jira PAT</button></div>
</form>
<p class="foot">链接 10 分钟内有效，仅发送给发起人。请勿转发。</p>
</main>
<script>
(function () {
  var path = __PATH_JS__;
  var state = __STATE_JS__;
  var dots = '••••••••••••';
  var labels = {nsdp: 'NSDP token', jira: 'Jira PAT'};
  var placeholders = {nsdp: '粘贴 NSDP token', jira: '粘贴 Jira PAT'};

  function showBanner(kind, text) {
    var slot = document.getElementById('banner-slot');
    var banner = document.createElement('div');
    banner.className = 'banner ' + kind;
    banner.setAttribute('role', kind === 'error' ? 'alert' : 'status');
    banner.textContent = text;
    slot.replaceChildren(banner);
  }

  function setConfigured(provider, configured) {
    var status = document.querySelector('.status[data-provider="' + provider + '"]');
    if (status) { status.hidden = !configured; }
    var input = document.querySelector('form[data-provider="' + provider + '"] input[name="token"]');
    if (input) { input.placeholder = configured ? dots : (placeholders[provider] || ''); }
  }

  Array.prototype.forEach.call(document.querySelectorAll('form.manage'), function (form) {
    form.addEventListener('submit', function (event) {
      if (!window.fetch) { return; }
      event.preventDefault();
      var provider = form.getAttribute('data-provider');
      var input = form.querySelector('input[name="token"]');
      var button = form.querySelector('button[type="submit"]');
      button.disabled = true;
      fetch(path + '?state=' + encodeURIComponent(state), {
        method: 'POST',
        headers: {'Content-Type': 'application/x-www-form-urlencoded', 'Accept': 'application/json'},
        body: 'provider=' + encodeURIComponent(provider) + '&token=' + encodeURIComponent(input.value)
      }).then(function (response) {
        return response.json().then(function (data) { return {ok: response.ok, data: data}; });
      }).then(function (result) {
        if (!result.ok) {
          showBanner('error', result.data.error || '保存失败，请重试。');
          return;
        }
        showBanner('success', '已保存 ' + (labels[provider] || provider) + '。可继续更新另一项。');
        input.value = '';
        var configured = result.data.configured || {};
        Object.keys(configured).forEach(function (name) {
          setConfigured(name, !!configured[name]);
        });
      }).catch(function () {
        showBanner('error', '保存失败，请检查网络后重试。');
      }).then(function () {
        button.disabled = false;
      });
    });
  });
})();
</script>
</body></html>"""

_SAVED_LABELS = {'nsdp': 'NSDP token', 'jira': 'Jira PAT'}
_DOTS = '••••••••••••'


def _manage_page(state, *, saved='', error='', configured=None):
    configured = configured or {}
    banner = ''
    if saved in _SAVED_LABELS:
        banner = ('<div class="banner success" role="status">已保存 '
                  + _SAVED_LABELS[saved] + '。可继续更新另一项。</div>')
    elif error:
        banner = '<div class="banner error" role="alert">' + escape(error) + '</div>'
    nsdp_ready = bool(configured.get('nsdp'))
    jira_ready = bool(configured.get('jira'))
    return (_MANAGE_TEMPLATE.replace('__STYLE__', _MANAGE_STYLE)
            .replace('__BANNER__', banner)
            .replace('__PATH_JS__', json.dumps(CREDENTIALS_MANAGE_PATH))
            .replace('__STATE_JS__', json.dumps(state))
            .replace('__PATH__', CREDENTIALS_MANAGE_PATH)
            .replace('__STATE__', escape(state))
            .replace('__NSDP_APPLY__', _NSDP_APPLY_URL)
            .replace('__JIRA_APPLY__', _JIRA_APPLY_URL)
            .replace('__NSDP_PLACEHOLDER__', _DOTS if nsdp_ready else '粘贴 NSDP token')
            .replace('__JIRA_PLACEHOLDER__', _DOTS if jira_ready else '粘贴 Jira PAT')
            .replace('__NSDP_STATUS_HIDDEN__', '' if nsdp_ready else 'hidden')
            .replace('__JIRA_STATUS_HIDDEN__', '' if jira_ready else 'hidden'))


def _api_error(exc: AuthError):
    status, code = _ERROR_MAP.get(exc.reason, (500, 'internal'))
    return status, {'error': {'code': code, 'message': 'details hidden'}}


class _Handler(BaseHTTPRequestHandler):
    service: 'AuthService | None' = None  # injected by build_server

    def log_message(self, *args):
        pass  # Never log request lines: they may carry codes/states.

    def _service(self) -> AuthService:
        service = self.service
        assert service is not None
        return service

    def _reply_json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:
            pass

    def _reply_page(self, status, html):
        body = html.encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:
            pass

    def _redirect(self, location, status=302):
        self.send_response(status)
        self.send_header('Location', location)
        self.send_header('Content-Length', '0')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.end_headers()

    def _read_json(self):
        raw_length = self.headers.get('Content-Length')
        if raw_length is None:
            raise AuthError('oauth_invalid_callback')
        try:
            length = int(raw_length)
        except ValueError:
            raise AuthError('oauth_invalid_callback') from None
        if not 0 <= length <= 8192:
            raise AuthError('oauth_invalid_callback')
        raw = self.rfile.read(length)
        try:
            value = json.loads(raw)
        except (ValueError, UnicodeDecodeError):
            raise AuthError('oauth_invalid_callback') from None
        if not isinstance(value, dict):
            raise AuthError('oauth_invalid_callback')
        return value

    def _read_manage_form(self):
        """The combined page posts ``provider`` (nsdp|jira) plus ``token``."""
        raw_length = self.headers.get('Content-Length')
        try:
            length = int(raw_length or '0')
        except ValueError:
            raise AuthError('nsdp_invalid_token') from None
        if not 0 <= length <= 8192:
            raise AuthError('nsdp_invalid_token')
        raw = self.rfile.read(length)
        try:
            fields = parse.parse_qs(raw.decode('utf-8'),
                                    keep_blank_values=True, max_num_fields=8)
        except (ValueError, UnicodeDecodeError):
            raise AuthError('nsdp_invalid_token') from None
        providers, tokens = fields.get('provider', []), fields.get('token', [])
        if set(fields) != {'provider', 'token'} or len(providers) != 1 or len(tokens) != 1:
            raise AuthError('nsdp_invalid_token')
        return providers[0], tokens[0]

    def do_GET(self):
        parsed = parse.urlsplit(self.path)
        if parsed.path == '/healthz':
            self._reply_json(200, {'status': 'ok'})
            return
        if parsed.path == '/oauth/callback':
            try:
                outcome = self._service().callback(parsed.query)
            except AuthError:
                outcome = {'outcome': 'invalid'}
            if outcome['outcome'] == 'success':
                if outcome.get('intent') == ADMIN_LOGIN_INTENT:
                    # admin discovery login: hand the state back to the admin
                    # site, which validates its own cookie and whitelist.
                    self._redirect(self._service().admin_callback_url(outcome['state']))
                elif outcome.get('intent') == GUI_LOGIN_INTENT:
                    self._reply_page(200, _GUI_SUCCESS_PAGE)
                else:
                    intent = outcome.get('intent') or ''
                    hint = f'（{intent}）' if intent else ''
                    self._reply_page(200, _SUCCESS_PAGE.format(intent=hint))
            elif outcome['outcome'] == 'denied':
                self._reply_page(403, _DENIED_PAGE)
            elif outcome['outcome'] == 'failed':
                self._reply_page(400, _FAILED_PAGE.format(stage=outcome.get('stage', 'validation')))
            else:
                self._reply_page(400, _INVALID_PAGE)
            return
        if parsed.path == CREDENTIALS_MANAGE_PATH:
            query = parse.parse_qs(parsed.query, keep_blank_values=True)
            state = query.get('state', [None])[0]
            saved = query.get('saved', [''])[0]
            try:
                configured = self._service().credentials_manage_status(state)
            except AuthError:
                self._reply_page(400, _INVALID_PAGE)
                return
            self._reply_page(200, _manage_page(state, saved=saved, configured=configured))
            return
        if parsed.path.startswith('/credentials/') and parsed.path.endswith('/status'):
            open_id = parsed.path[len('/credentials/'):-len('/status')]
            try:
                result = self._service().credential_status(open_id)
            except AuthError as exc:
                status, payload = _api_error(exc)
                self._reply_json(status, payload)
                return
            self._reply_json(200, result)
            return
        if parsed.path.startswith('/credentials/') and parsed.path.endswith('/token'):
            open_id = parsed.path[len('/credentials/'):-len('/token')]
            query = parse.parse_qs(parsed.query, keep_blank_values=True)
            rejected = query.get('rejected', [None])[0]
            provider = query.get('provider', ['feishu'])[0] or 'feishu'
            try:
                if provider == 'nsdp':
                    self._reply_json(200, self._service().get_nsdp_token(open_id))
                elif provider == 'jira':
                    self._reply_json(200, self._service().get_jira_token(open_id))
                elif provider == 'feishu':
                    self._reply_json(200, self._service().get_valid_token(open_id, rejected_token=rejected))
                else:
                    raise AuthError('nsdp_invalid_provider')
            except AuthError as exc:
                status, payload = _api_error(exc)
                self._reply_json(status, payload)
            return
        if parsed.path == '/authorize/status':
            query = parse.parse_qs(parsed.query, keep_blank_values=True, max_num_fields=4)
            states = query.get('state', [])
            try:
                if len(states) != 1:
                    raise AuthError('oauth_invalid_callback')
                result = self._service().authorize_status(states[0])
            except AuthError as exc:
                status, payload = _api_error(exc)
                self._reply_json(status, payload)
                return
            self._reply_json(200, result)
            return
        if parsed.path.startswith('/users/') and parsed.path.endswith('/profile'):
            open_id = parsed.path[len('/users/'):-len('/profile')]
            try:
                profile = self._service().user_profile(open_id)
            except AuthError as exc:
                status, payload = _api_error(exc)
                self._reply_json(status, payload)
                return
            if profile is None:
                self._reply_json(404, {'error': {'code': 'unknown_user',
                                                 'message': 'user never authorized'}})
                return
            self._reply_json(200, profile)
            return
        self._reply_json(404, {'error': {'code': 'not_found', 'message': 'unknown path'}})

    def do_POST(self):
        parsed = parse.urlsplit(self.path)
        if parsed.path == '/authorize/start':
            try:
                body = self._read_json()
                result = self._service().authorize_start(body.get('open_id'), body.get('intent') or '')
            except AuthError as exc:
                status, payload = _api_error(exc)
                self._reply_json(status, payload)
                return
            self._reply_json(200, result)
            return
        if parsed.path == CREDENTIALS_MANAGE_PATH + '/start':
            try:
                body = self._read_json()
                result = self._service().credentials_manage_start(body.get('open_id'))
            except AuthError as exc:
                status, payload = _api_error(exc)
                self._reply_json(status, payload)
                return
            self._reply_json(200, result)
            return
        if parsed.path == CREDENTIALS_MANAGE_PATH:
            query = parse.parse_qs(parsed.query, keep_blank_values=True)
            state = query.get('state', [None])[0]
            wants_json = 'application/json' in (self.headers.get('Accept') or '')
            try:
                provider, token = self._read_manage_form()
                outcome = self._service().credentials_manage_submit(state, provider, token)
            except AuthError as exc:
                try:
                    configured = self._service().credentials_manage_status(state)
                except AuthError:
                    if wants_json:
                        self._reply_json(400, {'error': '链接无效或已过期，请回到飞书重新发起。'})
                    else:
                        self._reply_page(400, _INVALID_PAGE)
                    return
                if exc.reason in ('nsdp_invalid_token', 'nsdp_invalid_provider'):
                    message = ('token 格式无效，请检查后重试。'
                               if exc.reason == 'nsdp_invalid_token'
                               else '未知的凭据类型。')
                    if wants_json:
                        self._reply_json(400, {'error': message})
                    else:
                        self._reply_page(400, _manage_page(state, error=message,
                                                           configured=configured))
                elif wants_json:
                    self._reply_json(400, {'error': '保存失败，请重试。'})
                else:
                    self._reply_page(400, _INVALID_PAGE)
                return
            if wants_json:
                self._reply_json(200, {'saved': outcome['provider'],
                                       'configured': self._service().credentials_manage_status(state)})
            else:
                self._redirect(f'{CREDENTIALS_MANAGE_PATH}?state={state}'
                               f'&saved={outcome["provider"]}', status=303)
            return
        if parsed.path.startswith('/credentials/') and parsed.path.endswith('/invalidate'):
            open_id = parsed.path[len('/credentials/'):-len('/invalidate')]
            try:
                body = self._read_json()
                if body.get('provider') not in ('nsdp', 'jira'):
                    raise AuthError('nsdp_invalid_provider')
                invalidate = (self._service().invalidate_jira if body['provider'] == 'jira'
                              else self._service().invalidate_nsdp)
                result = invalidate(open_id)
            except AuthError as exc:
                status, payload = _api_error(exc)
                self._reply_json(status, payload)
                return
            self._reply_json(200, result)
            return
        self._reply_json(404, {'error': {'code': 'not_found', 'message': 'unknown path'}})


class AuthServer(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, *args):
        pass  # No tracebacks that might include request data.


def build_server(service: AuthService, host='127.0.0.1', port=8381) -> AuthServer:
    handler = type('BoundHandler', (_Handler,), {'service': service})
    return AuthServer((host, port), handler)


def serve_forever(server: AuthServer):
    server.serve_forever()
