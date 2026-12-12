import { readFileSync } from 'node:fs';
import { Script, runInNewContext } from 'node:vm';
import test from 'node:test';
import assert from 'node:assert/strict';

const html = readFileSync(new URL('./whiteboard-flow.html', import.meta.url), 'utf8');
const script = html.match(/<script>([\s\S]*?)<\/script>/)[1];
new Script(script);
const evolve = runInNewContext(`${script.slice(0, script.indexOf('const root ='))}\nevolve`);
const initial = () => ({ auth: { oauth:false, jira:false, nsdp:false }, provider:null, saved:false, screen:'A', online:true, subscription:'requested', approval:'requested' });
const step = (s, ...commands) => commands.reduce(evolve, s);

test('continue requires OAuth and Jira in either order, with NSDP optional', () => {
  for (const [first, second] of [['oauth','jira'], ['jira','oauth']]) {
    let s = step(initial(), 'open', first, 'save', 'return', 'continue');
    assert.equal(s.screen, 'B');
    s = step(s, second, 'save', 'return', 'continue');
    assert.equal(s.screen, 'D');
    assert.equal(s.auth.nsdp, false);
  }
  assert.equal(step(initial(), 'nsdp', 'save', 'return', 'continue').screen, 'B');
});

test('saving stays on C until the user returns to B, without starting a meeting', () => {
  const s = initial(); s.online = false;
  const next = step(s, 'open', 'oauth', 'save');
  assert.equal(next.screen, 'C');
  assert.equal(next.auth.oauth, true);
  assert.equal(next.online, false);
  assert.equal(s.auth.oauth, false);
  assert.equal(step(next, 'return').screen, 'B');
});

test('D provides separate meeting, current-state and authorization entries', () => {
  const s = step(initial(), 'oauth', 'save', 'jira', 'save', 'continue');
  assert.equal(step(s, 'meetings').screen, 'M');
  assert.equal(step(s, 'status').screen, 'E');
  assert.equal(step(s, 'open').screen, 'B');
});

test('E supports approval, refusal, unsubscribe and offline', () => {
  assert.equal(step(initial(), 'approve').approval, 'approved');
  assert.equal(step(initial(), 'deny').approval, 'denied');
  assert.equal(step(initial(), 'unsubscribe').subscription, 'none');
  const s = step(initial(), 'offline');
  assert.equal(s.online, false);
  assert.equal(s.screen, 'E');
});
