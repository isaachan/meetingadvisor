export function snapshot(s, actor) {
  return { actor, feishu: s.feishu[actor], jira: actor === 'owner' && s.jira,
    nsdp: actor === 'owner' && s.nsdp, requestId: s.requestNumber,
    session: s.session ? { ...s.session } : null, subscription: s.subscription };
}

function send(s, card, actor = s.actor, text = '') {
  const message = { id: s.nextId++, card, actor, text, expired: false, snapshot: snapshot(s, actor) };
  s.chats[actor].push(message);
  return message;
}

function update(s, card, actor = s.actor, replacement = card) {
  const message = s.chats[actor].findLast(m => m.card === card && !m.expired);
  if (!message) return send(s, replacement, actor);
  message.card = replacement;
  message.snapshot = snapshot(s, actor);
  return message;
}

function status(s, actor = s.actor) { return send(s, 'status', actor); }
function note(s, text, actor = s.actor) { return send(s, 'notice', actor, text); }
function active(s) { return s.session?.phase === 'running'; }
function refreshLive(s) {
  if (s.chats.owner.some(m => m.card === 'status' && !m.expired)) update(s, 'status', 'owner');
  if (s.subscription === 'approved') update(s, 'subscription', 'subscriber');
}

export function initialState(scenario = 'owner') {
  const s = { scenario, actor: scenario === 'subscriber' ? 'subscriber' : 'owner',
    feishu: { owner: false, subscriber: false }, jira: false, nsdp: false,
    goals: { owner: 'start', subscriber: 'subscribe' }, session: null,
    sessionNumber: 0, requestNumber: 0, subscription: 'none', web: null, modal: null,
    nextId: 1, chats: { owner: [], subscriber: [] } };
  send(s, 'home', s.actor);
  if (scenario === 'subscriber' || scenario === 'resume') {
    s.feishu.owner = true;
    s.jira = true;
    s.session = { id: ++s.sessionNumber, phase: 'running', stream: 'receiving' };
    status(s, 'owner');
  }
  if (scenario === 'resume') advice(s);
  return s;
}

function continueGoal(s, actor) {
  if (!s.feishu[actor]) return send(s, 'auth', actor);
  return send(s, 'meetings', actor);
}

function openWeb(s, kind) { s.web = { kind, actor: s.actor, done: false, expired: false }; }

function advice(s) {
  if (!active(s) || s.session.stream !== 'receiving') {
    note(s, '尚未接收声音数据。先建立会话，再模拟客户端连接和声音接入。');
    return;
  }
  for (let index = 0; index < 4; index++) {
    const text = [
      '示例建议：这项变更可能影响关联任务，建议确认负责人。',
      '示例建议：建议把当前决定和待确认项分别记录。',
      '示例建议：后续安排需要明确完成时间。',
      '示例建议：可以在会后核对相关工单的最新状态。',
    ][index];
    send(s, 'advice', 'owner', text);
    if (s.subscription === 'approved') send(s, 'advice', 'subscriber', text);
  }
}

export function transition(current, action, payload = {}) {
  const s = structuredClone(current);
  if (payload.messageId) {
    const m = s.chats[s.actor].find(item => item.id === Number(payload.messageId));
    if (!m || m.expired) { note(s, '旧卡操作已失效，请通过底部菜单「当前状态」获取新控制卡。'); return s; }
    if (['stop', 'approve', 'deny', 'unsubscribe', 'revoke'].includes(action) && m.snapshot.session?.id !== s.session?.id) {
      note(s, '这张卡属于较早的会话。已为你获取当前状态。'); status(s); return s;
    }
    if (['approve', 'deny', 'unsubscribe', 'revoke'].includes(action) && m.snapshot.requestId !== s.requestNumber) {
      note(s, '这张卡属于较早的订阅申请，请查看当前状态。'); status(s); return s;
    }
  }
  switch (action) {
    case 'actor':
      if (!['owner', 'subscriber'].includes(payload.actor)) return s;
      s.actor = payload.actor;
      if (!s.chats[s.actor].length) send(s, 'home');
      break;
    case 'home': send(s, 'home'); break;
    case 'begin-start': case 'begin-subscribe':
      s.actor = action === 'begin-start' ? 'owner' : 'subscriber';
      s.goals[s.actor] = action === 'begin-start' ? 'start' : 'subscribe';
      continueGoal(s, s.actor); break;
    case 'meetings': continueGoal(s, s.actor); break;
    case 'choose':
      if (!s.feishu[s.actor]) send(s, 'auth');
      else if (s.actor === 'owner') send(s, active(s) ? 'status' : 'prepare');
      else send(s, !active(s) ? 'not-started' : ['requested', 'approved'].includes(s.subscription) ? 'subscription' : 'subscribe');
      break;
    case 'authorize': openWeb(s, 'oauth'); break;
    case 'jira': openWeb(s, 'jira'); break;
    case 'nsdp': openWeb(s, 'nsdp'); break;
    case 'guide': openWeb(s, 'guide'); break;
    case 'save-web': {
      const w = s.web;
      if (!w || w.expired || w.done || !['oauth', 'jira', 'nsdp'].includes(w.kind)) break;
      w.done = true;
      if (w.kind === 'oauth') { s.feishu[w.actor] = true; update(s, 'auth', w.actor, 'authorized'); }
      if (w.kind === 'jira') { s.jira = true; update(s, 'prepare', w.actor); }
      if (w.kind === 'nsdp') { s.nsdp = true; update(s, 'settings', w.actor); }
      break;
    }
    case 'back-chat':
      if (s.web) s.actor = s.web.actor;
      s.web = null; break;
    case 'expire-web':
      if (s.web && !s.web.done && ['oauth', 'jira', 'nsdp'].includes(s.web.kind)) s.web.expired = true;
      break;
    case 'refresh-prepare': update(s, 'prepare'); break;
    case 'refresh-auth':
      if (s.feishu[s.actor]) update(s, 'auth', s.actor, 'authorized');
      else note(s, '飞书尚未授权。请点击「授权飞书」完成授权。');
      break;
    case 'start':
      if (s.actor !== 'owner') { note(s, '本示例会议由李明负责。你可以申请订阅。'); break; }
      if (!s.feishu.owner || !s.jira) { send(s, 'prepare'); break; }
      if (!active(s)) {
        s.session = { id: ++s.sessionNumber, phase: 'running', stream: 'none' };
        s.subscription = 'none';
      }
      status(s); break;
    case 'summon': status(s); break;
    case 'refresh-status': update(s, 'status'); break;
    case 'settings': send(s, 'settings'); break;
    case 'connect':
      if (active(s) && ['none', 'lost'].includes(s.session.stream)) { s.session.stream = 'connected'; refreshLive(s); }
      break;
    case 'receive':
      if (active(s) && s.session.stream === 'connected') {
        s.session.stream = 'receiving'; refreshLive(s);
        note(s, '已开始接收本场声音数据。', 'owner');
      }
      break;
    case 'disconnect':
      if (active(s) && ['connected', 'receiving'].includes(s.session.stream)) {
        s.session.stream = 'lost'; refreshLive(s);
        note(s, '本场声音连接已中断，请检查客户端与网络。', 'owner');
      }
      break;
    case 'advice': advice(s); break;
    case 'subscribe':
      if (s.actor !== 'subscriber') { note(s, '你是本场负责人，可切换王芳视角体验申请。'); break; }
      if (!s.feishu.subscriber) { send(s, 'auth'); break; }
      if (!active(s)) { send(s, 'not-started'); break; }
      if (['requested', 'approved'].includes(s.subscription)) { update(s, 'subscription'); break; }
      s.subscription = 'requested';
      s.requestNumber++;
      send(s, 'subscription', 'subscriber'); send(s, 'approval', 'owner'); break;
    case 'approve': case 'deny': case 'expire-approval':
      if (action !== 'expire-approval' && s.actor !== 'owner') break;
      if (s.subscription !== 'requested' || !active(s)) { note(s, '申请已处理或已失效。'); break; }
      s.subscription = action === 'approve' ? 'approved' : action === 'deny' ? 'denied' : 'expired';
      update(s, 'approval', 'owner'); update(s, 'subscription', 'subscriber');
      note(s, action === 'approve' ? '负责人已同意。从下一条新建议起发送，不补发历史。'
        : action === 'deny' ? '负责人未同意本次申请。' : '申请已过期，可以重新申请。', 'subscriber');
      break;
    case 'unsubscribe':
      if (s.actor !== 'subscriber') break;
      s.subscription = 'cancelled'; update(s, 'subscription', 'subscriber');
      if (s.chats.owner.some(m => m.card === 'approval')) update(s, 'approval', 'owner');
      break;
    case 'manage': send(s, s.subscription === 'requested' ? 'approval' : 'subscribers'); break;
    case 'revoke':
      if (s.actor === 'owner' && s.subscription === 'approved') {
        s.subscription = 'revoked'; update(s, 'subscription', 'subscriber'); update(s, 'subscribers', 'owner');
        note(s, '负责人已撤销你的订阅，后续建议不再发送。', 'subscriber');
      }
      break;
    case 'stop':
      if (s.actor === 'owner' && active(s)) s.modal = 'stop';
      else status(s);
      break;
    case 'cancel-stop': s.modal = null; break;
    case 'confirm-stop':
      if (s.modal === 'stop' && s.actor === 'owner' && active(s)) {
        s.session.phase = 'ended'; s.session.stream = 'none';
        if (['approved', 'requested'].includes(s.subscription)) {
          s.subscription = 'ended'; update(s, 'subscription', 'subscriber');
          note(s, '负责人已停止本场会参谋，不再发送新建议。', 'subscriber');
        }
        update(s, 'status', 'owner');
      }
      s.modal = null; break;
    case 'invite': send(s, 'invite'); break;
    case 'visit-invite': s.web = { kind: 'invite', actor: 'subscriber', done: false, expired: false }; break;
    case 'accept-invite':
      s.actor = 'subscriber'; s.web = null;
      send(s, s.feishu.subscriber ? 'subscribe' : 'auth'); break;
    case 'expire-cards':
      for (const actor of ['owner', 'subscriber']) for (const m of s.chats[actor]) {
        if (!['notice', 'advice'].includes(m.card)) m.expired = true;
      }
      note(s, '已模拟旧卡操作失效。底部「当前状态」菜单仍可获取新控制卡。');
      break;
    case 'text':
      if (payload.text?.trim() === '状态') status(s);
      else if (payload.text?.trim() === '开始') send(s, 'home');
      else note(s, '本原型支持发送「状态」或「开始」，也可以直接使用底部菜单。');
      break;
  }
  if (s.session?.id !== current.session?.id || s.session?.phase !== current.session?.phase
    || s.subscription !== current.subscription || s.requestNumber !== current.requestNumber) {
    for (const actor of ['owner', 'subscriber']) for (const m of s.chats[actor]) {
      if (m.card === 'meetings' && !m.expired) m.snapshot = snapshot(s, actor);
    }
  }
  return s;
}
