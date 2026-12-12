import { initialState, transition } from './model.mjs';

export function escape(value) {
  return String(value ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function action(label, name, primary = false) { return { label, name, primary }; }

function statusContent(p) {
  if (p.actor === 'subscriber') return subscriptionContent(p);
  if (!p.session) return { title: '当前没有进行中的会参谋', body: '<p>选择一场会议，开启会参谋或申请订阅。</p>',
    actions: [action('选择会议', 'meetings', true)] };
  if (p.session.phase === 'ended') return { title: '本场会参谋已结束', body: '<p>负责人已停止本场服务，不再接收声音或生成新建议。飞书会议继续。</p>',
    actions: [action('选择其他会议', 'meetings')] };
  const view = {
    none: ['会话已建立，等待客户端连接', '本场连接：等待客户端接入', '请在电脑上打开会参谋客户端，登录同一飞书账号，选择本场会议并开始连接。'],
    connected: ['已连接，等待声音数据', '本场连接：已连接', '声音数据：尚未收到。请检查客户端的声音接入状态。'],
    receiving: ['正在接收会议声音', '本场连接：已连接', '正在接收客户端发送的声音数据。新建议将发送到飞书私聊。'],
    lost: ['本场声音连接已中断', '本场连接：已断开', '请检查客户端与网络，并确认仍在本场飞书会议。'],
  }[p.session.stream];
  return { title: view[0], body: `<p class="meeting-name">项目例会</p><div class="status-line">${view[1]}</div><p>${view[2]}</p><p class="muted">状态截至本次查询／更新。接收到数据不代表其中一定有人声。</p>`,
    actions: [action('查看客户端指引', 'guide'), action('刷新状态', 'refresh-status'),
      ...(p.session.stream === 'receiving' ? [action('管理订阅', 'manage'), action('获取订阅邀请', 'invite')] : []), action('停止会参谋', 'stop')],
    footer: '找不到控制卡？随时点底部菜单「当前状态」，或发送「状态」。' };
}

function subscriptionContent(p) {
  const values = {
    none: ['当前没有进行中的订阅', '你可以申请接收会议的新建议。', [action('选择会议', 'meetings', true)]],
    requested: ['申请已送达，等待同意', '负责人：李明。审批结果会在这里更新，并另行通知你。', [action('撤回申请', 'unsubscribe')]],
    approved: ['已订阅，等下一条建议', '新建议会直接发送到本段私聊，不补发历史内容。无需安装客户端或提交 Jira／NSDP token。', [action('取消订阅', 'unsubscribe')]],
    denied: ['本次申请未获同意', '你尚未订阅这场会议。可以联系负责人了解情况。', [action('选择其他会议', 'meetings')]],
    expired: ['申请已过期', '负责人未在截止时间前处理。会议仍在服务时可以重新申请。', [action('重新申请', 'subscribe', true)]],
    cancelled: ['已撤回申请或取消订阅', '不会再收到本次订阅的新建议。再次申请需要负责人同意。', [action('重新申请', 'subscribe')]],
    revoked: ['负责人已撤销你的订阅', '后续建议不再发送。如需继续接收，可以重新申请。', [action('重新申请', 'subscribe')]],
    ended: ['本场订阅已结束', '负责人已停止本场会参谋，不再发送新建议。', [action('选择其他会议', 'meetings')]],
  }[p.subscription];
  return { title: values[0], body: `<p class="meeting-name">项目例会</p><p>${values[1]}</p>`, actions: values[2],
    footer: '随时点菜单「当前状态」，或发送「状态」，获取最新控制卡。' };
}

export function cardContent(m) {
  const p = m.snapshot;
  switch (m.card) {
    case 'home': return { code: 'A1', title: '会议里，有我帮你盯着', body: '<p>会议进行时，我会把相关建议发到你的飞书私聊。</p><hr><p><strong>这次你想做什么？</strong></p>',
      actions: [action('为我的会议开启会参谋', 'begin-start', true), action('订阅一场会议的建议', 'begin-subscribe'), action('查看当前状态', 'summon'), action('连接与设置', 'settings')],
      footer: '开启者需要桌面客户端；订阅者无需安装。演示中开启路径使用李明视角，订阅路径使用王芳视角。' };
    case 'auth': return { code: 'A2', title: '先连接你的飞书', body: '<p>用于识别你的身份，并查找你参与的会议。</p><p class="muted">具体访问范围会在飞书授权页列出。</p>',
      actions: [action('授权飞书', 'authorize', true), action('刷新授权状态', 'refresh-auth'), action('查看使用入口', 'home')] };
    case 'authorized': return { code: 'G2', title: '飞书已连接，可以继续', body: '<p>继续刚才的操作，无需重新输入会议信息。</p>', actions: [action('继续选择会议', 'meetings', true), action('重新选择操作', 'home')] };
    case 'meetings': {
      const online = p.session?.phase === 'running';
      const subscribed = online && p.subscription === 'approved';
      return { code: 'A3', title: '你想用在哪场会议？', meetingName: '项目例会',
        body: `<p class="meeting-meta">今天 14:00–15:00 · ${p.actor === 'owner' ? '你是负责人' : '负责人：李明'} · ${online ? '已上线' : '未上线'}</p>`,
        actions: [p.actor === 'owner' ? action(online ? '下线' : '上线', online ? 'stop' : 'choose', !online)
          : action(subscribed ? '退订' : online && p.subscription === 'requested' ? '申请中' : '订阅', subscribed ? 'unsubscribe' : 'choose', !subscribed)] };
    }
    case 'prepare': return { code: p.jira ? 'B2' : 'B1', title: p.jira ? '可以开启会参谋了' : '连接 Jira 后，就能开启',
      body: `<div class="checklist"><p>✓ 飞书已连接</p><p>${p.jira ? '✓ Jira 已连接' : '○ Jira 待连接'}</p></div><p>开启后，再在电脑上使用客户端连接本场会议。</p><p class="muted">这里不检查客户端是否安装或就绪；NSDP 可选。</p>`,
      actions: [p.jira ? action('开启会参谋', 'start', true) : action('连接 Jira', 'jira', true), action('客户端下载与使用指引', 'guide'), action('刷新账号配置', 'refresh-prepare')] };
    case 'status': return { code: p.session?.stream === 'receiving' ? 'D1 / H2' : 'B3 / H2', ...statusContent(p) };
    case 'subscribe': return { code: 'C1', title: '接收「项目例会」的新建议', body: '<p>负责人：李明 · 会参谋正在服务</p><p>负责人同意后，新建议会发送到你的飞书私聊。不补发历史，随时可取消。</p>', actions: [action('向负责人申请订阅', 'subscribe', true), action('选择其他会议', 'meetings')] };
    case 'subscription': return { code: 'C2 / C4', ...subscriptionContent(p) };
    case 'approval': {
      const labels = { approved: '已同意订阅', denied: '已拒绝申请', expired: '申请已过期', cancelled: '申请已撤回', ended: '会议已结束', none: '本次申请已失效' };
      return { code: 'C3', title: p.subscription === 'requested' ? '王芳想订阅「项目例会」' : labels[p.subscription], body: '<p>申请人：王芳 · 产品团队（示例）</p><p>同意后，对方将接收本场会议之后的新建议。</p>',
        actions: p.subscription === 'requested' ? [action('同意订阅', 'approve', true), action('拒绝', 'deny')] : [] };
    }
    case 'subscribers': return { code: 'D1', title: '本场订阅管理', body: `<p>项目例会</p><p>${p.subscription === 'approved' ? '王芳 · 已订阅' : '当前没有已批准的订阅者。'}</p>`, actions: p.subscription === 'approved' ? [action('撤销王芳的订阅', 'revoke')] : [action('查看当前状态', 'summon')] };
    case 'settings': return p.actor === 'subscriber' ? { code: 'E3', title: '我的连接', body: `<p>飞书：${p.feishu ? '已连接' : '未连接'}</p><p>订阅者无需提交 Jira 或 NSDP token。</p>`, actions: [action('查看当前状态', 'summon')] } : { code: 'E3', title: '我的连接', body: `<div class="checklist"><p>飞书：${p.feishu ? '已连接' : '未连接'}</p><p>Jira：${p.jira ? '已连接' : '未连接'}</p><p>NSDP：${p.nsdp ? '已连接' : '未连接'} · 可选</p></div><p class="muted">NSDP 不影响开启会议，需要版本计划数据时再连接。</p>`, actions: [action('连接／更新 Jira', 'jira'), action('连接 NSDP', 'nsdp')] };
    case 'not-started': return { code: 'C0', title: '这场会议尚未开启会参谋', body: '<p>请先联系负责人开启，再回来申请订阅。</p>', actions: [action('刷新会议状态', 'choose', true), action('选择其他会议', 'meetings')] };
    case 'invite': return { code: 'G3', title: '邀请订阅「项目例会」', body: '<p>通过下方入口申请订阅，负责人同意后接收新建议。</p><p class="muted">实际使用时，由负责人通过飞书消息菜单手动转发这条邀请。</p>', actions: [action('模拟参会者打开邀请', 'visit-invite', true)] };
    default: return { title: '会参谋', body: '', actions: [] };
  }
}

export function renderMessage(m) {
  if (m.card === 'notice') return `<p class="notice">${escape(m.text)}</p>`;
  if (m.card === 'advice') return `<article class="advice"><span class="kind feishu">飞书卡片 · 会中建议</span><p>${escape(m.text)}</p></article>`;
  const c = cardContent(m);
  const buttons = c.actions.map(a => `<button data-action="${a.name}" data-message-id="${m.id}" class="${a.primary ? 'primary' : ''}" ${m.expired ? 'disabled' : ''}>${escape(a.label)}</button>`).join('');
  const content = c.meetingName
    ? `<section class="meeting-row"><div class="meeting-heading"><p class="meeting-name">${escape(c.meetingName)}</p><div class="meeting-actions">${buttons}</div></div>${c.body}</section>`
    : `${c.body}${buttons ? `<div class="card-actions">${buttons}</div>` : ''}`;
  return `<article class="message-card ${m.expired ? 'expired' : ''}" data-message="${m.id}">
    <header><span class="kind feishu">飞书卡片</span><span class="card-code">${escape(c.code || '')}</span></header>
    <div class="card-body"><h2>${escape(c.title)}</h2>${content}
    ${c.footer ? `<p class="muted">${escape(c.footer)}</p>` : ''}
    ${m.expired ? '<p class="expiry-note">旧卡操作已过期，请使用底部菜单「当前状态」。</p>' : ''}</div></article>`;
}

export function renderWeb(w) {
  let body;
  const names = { oauth: '飞书授权', jira: '连接 Jira', nsdp: '连接 NSDP', guide: '客户端指引', invite: '订阅入口' };
  if (w.expired) body = '<h2>这个链接已过期</h2><p>你已完成的配置没有丢失。返回飞书，在原卡片上重新获取连接链接。</p><button class="primary" data-action="back-chat">返回飞书</button>';
  else if (w.done) body = `<div class="success-mark">✓</div><h2>${w.kind === 'oauth' ? '飞书已连接' : '验证并保存成功'}</h2><p>原卡片已更新。请点击按钮返回飞书，继续刚才的操作。</p><button class="primary" data-action="back-chat">返回飞书</button>`;
  else if (w.kind === 'oauth') body = '<h2>授权会参谋使用飞书信息</h2><p>这是授权网页的示意，实际授权范围以飞书页面为准。</p><ul><li>识别你的身份</li><li>查找你参与的会议</li></ul><button class="primary" data-action="save-web">模拟同意授权</button><button data-action="back-chat">取消并返回飞书</button>';
  else if (w.kind === 'guide') body = '<h2>用电脑连接本场会议</h2><ol><li>下载并打开会参谋客户端。</li><li>登录与 Bot 相同的飞书账号。</li><li>在 Bot 开启本场会话。</li><li>客户端选择本场会议，按提示完成权限设置并开始连接。</li></ol><p class="muted">本原型不下载软件。左侧「客户端连接」按钮用于模拟实际接入。</p><button class="primary" data-action="back-chat">返回飞书</button>';
  else if (w.kind === 'invite') body = '<h2>订阅「项目例会」</h2><p>负责人：李明。接下来进入你与 Bot 的私聊，完成身份授权并提交订阅申请。</p><p class="muted">邀请链接不代表已获准订阅。</p><button class="primary" data-action="accept-invite">以王芳身份打开 Bot</button>';
  else body = `<h2>${names[w.kind]}</h2><p>用于读取你有权限访问的${w.kind === 'jira' ? '工单' : '版本计划数据'}。</p><label>演示凭据<input readonly value="演示值已提供，无需输入真实 token" aria-label="演示凭据，不接收真实 token"></label><p class="muted">这里只模拟专用凭据网页。真实产品在此验证并保存 token，不在聊天中回显。</p><button class="primary" data-action="save-web">模拟验证并保存</button><button data-action="back-chat">返回飞书</button>`;
  return `<div class="browser-bar"><span class="browser-dots">● ● ●</span><span>会参谋 / ${names[w.kind]}</span><span class="kind webpage">普通网页</span></div><div class="web-content">${body}</div>`;
}

if (typeof document !== 'undefined') {
  let state = initialState();
  const byId = id => document.getElementById(id);
  function render() {
    byId('actor').value = state.actor;
    byId('chat-log').innerHTML = state.chats[state.actor].map(renderMessage).join('');
    byId('chat-pane').hidden = Boolean(state.web);
    byId('web-pane').hidden = !state.web;
    byId('web-pane').innerHTML = state.web ? renderWeb(state.web) : '';
    byId('surface-label').className = `kind ${state.web ? 'webpage' : 'feishu'}`;
    byId('surface-label').textContent = state.web ? '普通网页' : '飞书私聊 · 消息卡片';
    byId('stage-context').textContent = state.web ? '网页完成后，点击返回飞书' : state.actor === 'owner' ? '李明的私聊' : '王芳的私聊';
    document.querySelectorAll('[data-scenario]').forEach(b => {
      b.classList.toggle('selected', b.dataset.scenario === state.scenario);
      b.setAttribute('aria-pressed', String(b.dataset.scenario === state.scenario));
    });
    const running = state.session?.phase === 'running';
    byId('sim-connect').disabled = !running || ['connected', 'receiving'].includes(state.session?.stream);
    byId('sim-receive').disabled = !running || state.session?.stream !== 'connected';
    byId('sim-disconnect').disabled = !running || !['connected', 'receiving'].includes(state.session?.stream);
    byId('sim-advice').disabled = !running || state.session?.stream !== 'receiving';
    byId('sim-expire-web').disabled = !state.web || state.web.done || !['oauth', 'jira', 'nsdp'].includes(state.web.kind);
    byId('sim-expire-approval').disabled = state.subscription !== 'requested';
    byId('stage-note').textContent = state.web ? '当前界面是普通网页。授权或保存只更新状态，不会自动替你开启会议。'
      : state.subscription === 'requested' ? '切换到「负责人 · 李明」视角，点击同意或拒绝，再切回王芳查看结果。'
      : running ? '可以用左侧控制模拟连接和新建议，再从底部「当前状态」召唤新控制卡。'
      : '先选择这次要做什么。只有开启者需要 Jira；NSDP 始终可选。';
    const dialog = byId('confirm-dialog');
    if (state.modal && !dialog.open) dialog.showModal();
    else if (!state.modal && dialog.open) dialog.close();
    byId('actor').disabled = Boolean(state.web || state.modal);
    requestAnimationFrame(() => { byId('chat-log').scrollTop = byId('chat-log').scrollHeight; });
  }
  document.addEventListener('click', event => {
    const button = event.target.closest('button');
    if (!button || button.disabled) return;
    if (button.dataset.scenario) state = initialState(button.dataset.scenario);
    else if (button.dataset.action) state = transition(state, button.dataset.action, { messageId: button.dataset.messageId });
    else return;
    render();
  });
  byId('actor').addEventListener('change', event => { state = transition(state, 'actor', { actor: event.target.value }); render(); });
  byId('message-form').addEventListener('submit', event => {
    event.preventDefault();
    state = transition(state, 'text', { text: byId('message-input').value });
    byId('message-input').value = ''; render();
  });
  byId('confirm-dialog').addEventListener('cancel', event => { event.preventDefault(); state = transition(state, 'cancel-stop'); render(); });
  render();
}
