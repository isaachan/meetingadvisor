import test from 'node:test';
import assert from 'node:assert/strict';
import { initialState, transition } from './model.mjs';
import { cardContent, escape, renderMessage, renderWeb } from './app.mjs';

const step = (s, ...actions) => actions.reduce((value, action) => transition(value, action), s);
const last = s => s.chats[s.actor].at(-1);
const meeting = s => s.chats[s.actor].findLast(m => m.card === 'meetings');
const meetingAction = s => cardContent(meeting(s)).actions[0];
const clickMeeting = s => transition(s, meetingAction(s).name, { messageId: meeting(s).id });

test('A3 owner action changes from online to offline and retains stop confirmation', () => {
  let s = step(initialState(), 'authorize', 'save-web', 'back-chat', 'meetings');
  assert.equal(meetingAction(s).label, '上线');
  const cardId = meeting(s).id;
  s = clickMeeting(s);
  assert.equal(last(s).card, 'prepare');
  s = step(s, 'jira', 'save-web', 'back-chat', 'start');
  assert.equal(meeting(s).id, cardId);
  assert.equal(meetingAction(s).label, '下线');
  s = clickMeeting(s);
  assert.equal(s.modal, 'stop');
  assert.equal(s.session.phase, 'running');
  s = step(s, 'cancel-stop');
  assert.equal(meetingAction(s).label, '下线');
  s = step(clickMeeting(s), 'confirm-stop');
  assert.equal(s.session.phase, 'ended');
  assert.equal(meetingAction(s).label, '上线');
});

test('A3 subscription action follows approval, unsubscribe, revoke and meeting end', () => {
  let s = step(initialState('subscriber'), 'authorize', 'save-web', 'back-chat', 'meetings');
  assert.equal(meetingAction(s).label, '订阅');
  s = step(clickMeeting(s), 'subscribe');
  assert.equal(meetingAction(s).label, '申请中');
  assert.equal(last(clickMeeting(s)).card, 'subscription');
  s = step(transition(s, 'actor', { actor: 'owner' }), 'approve');
  s = transition(s, 'actor', { actor: 'subscriber' });
  assert.equal(meetingAction(s).label, '退订');
  const approved = s;
  s = clickMeeting(s);
  assert.equal(s.subscription, 'cancelled');
  assert.equal(meetingAction(s).label, '订阅');
  assert.equal(step(s, 'advice').chats.subscriber.filter(m => m.card === 'advice').length, 0);
  for (const actions of [['revoke'], ['stop', 'confirm-stop']]) {
    let changed = step(transition(approved, 'actor', { actor: 'owner' }), ...actions);
    changed = transition(changed, 'actor', { actor: 'subscriber' });
    assert.equal(meetingAction(changed).label, '订阅');
  }
});

test('expired A3 controls remain disabled after session state changes', () => {
  let s = step(initialState('resume'), 'meetings', 'expire-cards', 'stop', 'confirm-stop');
  const old = meeting(s);
  assert.match(renderMessage(old), /disabled/);
  s = transition(s, 'stop', { messageId: old.id });
  assert.equal(s.modal, null);
});

test('first use authorizes, saves Jira and creates a session before client connection', () => {
  let s = step(initialState(), 'begin-start', 'authorize', 'save-web');
  assert.equal(s.web.kind, 'oauth');
  assert.equal(s.web.done, true);
  assert.equal(s.session, null);
  s = step(s, 'back-chat', 'meetings', 'choose');
  assert.equal(last(s).card, 'prepare');
  s = step(s, 'jira', 'save-web');
  assert.equal(s.web.kind, 'jira');
  assert.equal(s.session, null);
  s = step(s, 'back-chat', 'start');
  assert.equal(s.session.stream, 'none');
  assert.equal(s.nsdp, false);
  assert.match(cardContent(last(s)).title, /等待客户端/);
  s = step(s, 'connect');
  assert.match(cardContent(last(s)).title, /等待声音数据/);
  s = step(s, 'receive');
  assert.match(cardContent(s.chats.owner.findLast(m => m.card === 'status')).title, /正在接收/);
});

test('Jira is required to start; no client heartbeat or NSDP gate is invented', () => {
  let s = step(initialState(), 'start');
  assert.equal(s.session, null);
  s = step(s, 'authorize', 'save-web', 'back-chat', 'jira', 'save-web', 'back-chat', 'start');
  assert.equal(s.session.phase, 'running');
  assert.equal(s.session.stream, 'none');
  assert.equal(s.nsdp, false);
  const id = s.session.id;
  assert.equal(step(s, 'start').session.id, id);
});

test('subscriber needs only Feishu; approval delivers future advice without history', () => {
  let s = step(initialState('subscriber'), 'begin-subscribe', 'authorize', 'save-web', 'back-chat', 'choose', 'subscribe');
  assert.equal(s.subscription, 'requested');
  const subSettings = step(s, 'settings');
  assert.equal(last(subSettings).snapshot.jira, false);
  assert.equal(last(subSettings).snapshot.nsdp, false);
  assert.ok(!cardContent(last(subSettings)).actions.some(a => a.name === 'jira'));
  s = step(s, 'advice');
  assert.equal(s.chats.subscriber.filter(m => m.card === 'advice').length, 0);
  s = transition(s, 'actor', { actor: 'owner' });
  s = step(s, 'approve');
  assert.equal(s.chats.subscriber.filter(m => m.card === 'advice').length, 0);
  s = step(s, 'advice');
  assert.equal(s.chats.subscriber.filter(m => m.card === 'advice').length, 4);
});

test('subscriber cannot approve or stop a meeting', () => {
  let s = initialState('subscriber');
  s = step(s, 'approve', 'stop', 'confirm-stop');
  assert.equal(s.session.phase, 'running');
  assert.equal(s.modal, null);
  assert.equal(s.subscription, 'none');
});

test('menu and text summon a new current card after advice and expired controls', () => {
  let s = initialState('resume');
  const old = s.chats.owner.find(m => m.card === 'status');
  assert.equal(last(s).card, 'advice');
  s = step(s, 'expire-cards', 'summon');
  assert.equal(last(s).card, 'status');
  assert.ok(last(s).id > old.id);
  assert.equal(last(s).expired, false);
  const sessionId = s.session.id;
  s = transition(s, 'text', { text: '状态' });
  assert.equal(last(s).card, 'status');
  assert.equal(s.session.id, sessionId);
  const unchanged = transition(s, 'stop', { messageId: old.id });
  assert.equal(unchanged.modal, null);
});

test('disconnect and recovery describe actual channel state', () => {
  let s = step(initialState('resume'), 'disconnect');
  assert.equal(s.session.stream, 'lost');
  assert.match(cardContent(s.chats.owner.findLast(m => m.card === 'status')).title, /连接已中断/);
  assert.match(last(s).text, /连接已中断/);
  s = step(s, 'connect', 'receive');
  assert.equal(s.session.stream, 'receiving');
});

test('stop requires confirmation and closes subscriber delivery', () => {
  let s = initialState('subscriber');
  s = step(s, 'authorize', 'save-web', 'back-chat', 'subscribe');
  s = transition(s, 'actor', { actor: 'owner' });
  s = step(s, 'approve', 'stop');
  assert.equal(s.session.phase, 'running');
  assert.equal(s.modal, 'stop');
  s = step(s, 'cancel-stop');
  assert.equal(s.session.phase, 'running');
  s = step(s, 'stop', 'confirm-stop');
  assert.equal(s.session.phase, 'ended');
  assert.equal(s.subscription, 'ended');
  assert.equal(s.chats.subscriber.findLast(m => m.card === 'subscription').snapshot.subscription, 'ended');
});

test('old session controls cannot stop a later session', () => {
  let s = initialState('resume');
  const old = s.chats.owner.find(m => m.card === 'status');
  s = step(s, 'stop', 'confirm-stop', 'start');
  const sessionId = s.session.id;
  s = transition(s, 'stop', { messageId: old.id });
  assert.equal(s.modal, null);
  assert.equal(s.session.id, sessionId);
});

test('old approvals cannot approve a later subscription request', () => {
  let s = step(initialState('subscriber'), 'authorize', 'save-web', 'back-chat', 'subscribe');
  const old = s.chats.owner.find(m => m.card === 'approval');
  s = step(s, 'unsubscribe', 'subscribe');
  s = transition(s, 'actor', { actor: 'owner' });
  s = transition(s, 'approve', { messageId: old.id });
  assert.equal(s.subscription, 'requested');
});

test('web link expiry does not configure credentials and returning leaves a fresh link action', () => {
  let s = step(initialState(), 'begin-start', 'authorize', 'expire-web', 'save-web');
  assert.equal(s.feishu.owner, false);
  assert.equal(s.web.expired, true);
  assert.match(renderWeb(s.web), /普通网页/);
  s = step(s, 'back-chat', 'authorize', 'save-web');
  assert.equal(s.feishu.owner, true);
});

test('denial, timeout, withdrawal and revoke all terminate the appropriate request', () => {
  const requested = step(initialState('subscriber'), 'authorize', 'save-web', 'back-chat', 'subscribe');
  assert.equal(step(requested, 'expire-approval').subscription, 'expired');
  assert.equal(step(requested, 'unsubscribe').subscription, 'cancelled');
  let owner = transition(requested, 'actor', { actor: 'owner' });
  assert.equal(step(owner, 'deny').subscription, 'denied');
  owner = step(owner, 'approve', 'manage', 'revoke');
  assert.equal(owner.subscription, 'revoked');
});

test('all rendered messages and web surfaces carry explicit type labels and escaped text', () => {
  const s = initialState();
  assert.match(renderMessage(last(s)), /飞书卡片/);
  assert.match(renderWeb({ kind: 'guide', actor: 'owner' }), /普通网页/);
  assert.equal(escape('<script>"&'), '&lt;script&gt;&quot;&amp;');
  assert.ok(!renderMessage({ card: 'notice', text: '<script>bad()</script>' }).includes('<script>'));
});
