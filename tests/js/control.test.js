// DOM tests for the Discobox website control page (site/discobox/control.html). It talks to the gateway API, which is
// faked here exactly as the real one answers. Run by tests/test_control_page.py: CONTROL_HTML=<file> node --test <this file>
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const { JSDOM } = require('jsdom');

const API = 'https://api.novaroma-homelab.uk';
const SITE = 'https://discobox.novaroma-homelab.uk/control.html';
const fragment = fs.readFileSync(process.env.CONTROL_HTML, 'utf8');

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function until(check, ms = 2500) {
  const start = Date.now();
  while (Date.now() - start < ms) { if (check()) return; await sleep(10); }
  throw new Error('timed out waiting for: ' + check.toString());
}
const b64 = (obj) => Buffer.from(JSON.stringify(obj)).toString('base64url');
const jwt = (payload) => `${b64({ alg: 'HS256', typ: 'JWT' })}.${b64(payload)}.signature`;
const inAnHour = () => Math.floor(Date.now() / 1000) + 3600;

function makeApi(opts = {}) {
  const api = {
    calls: [], stateCalls: 0, commands: {}, nextId: 1, fail: false, rejectToken: false, forbidState: false,
    users: { alice: { password: 'pw', role: 'user' }, admin: { password: 'pw', role: 'admin' }, root: { password: 'pw', role: 'Root' } },
    state: { slug: 'discobox', online: true, age_s: 2, health: 'ok', is_active: true, last_seen: '2026-12-05T10:00:00Z',
      state: { running: true, audio: true, track: 3, title: 'Song', artist: 'Band', volume: 8, max: 30, rssi: -50, uptime_s: 3725, fw: 'Discobox 0.5' } },
    commandError: null, flow: ['pending', 'delivered', 'done'], result: null,
    recent: [{ id: 5, action: 'next', status: 'done', result: null, user: { id: 2, username: 'alice' }, created_at: '2026-12-05T10:00:00Z' }],
    ...opts,
  };
  const res = (status, body) => ({ ok: status >= 200 && status < 300, status, headers: { get: () => 'application/json' }, json: async () => body, text: async () => JSON.stringify(body) });
  api.fetch = async (url, init = {}) => {
    const headers = Object.fromEntries(Object.entries(init.headers || {}).map(([k, v]) => [k.toLowerCase(), v]));
    const call = { url: String(url), method: (init.method || 'GET').toUpperCase(), headers, body: init.body ? JSON.parse(init.body) : null };
    api.calls.push(call);
    if (api.fail) throw new TypeError('Failed to fetch');
    const path = call.url.replace(/^https?:\/\/[^/]+/, '');
    if (call.method === 'POST' && path === '/v1/auth/tokens') {
      const user = api.users[call.body.username];
      if (!user || user.password !== call.body.password) return res(401, { title: 'Unauthorized', status: 401, detail: 'Bad credentials' });
      if (api.loginStatus) return res(api.loginStatus, { detail: 'x' });
      return res(201, { access_token: jwt({ sub: '1', username: call.body.username, role: user.role, exp: inAnHour() }), token_type: 'bearer' });
    }
    const token = (headers.authorization || '').replace(/^Bearer /, '');
    let claims = null;
    try { claims = JSON.parse(Buffer.from(token.split('.')[1], 'base64url').toString()); } catch (e) { /* no token */ }
    if (!claims || api.rejectToken || claims.exp * 1000 < Date.now()) return res(401, { title: 'Unauthorized', status: 401, detail: 'Invalid or expired token' });
    const isAdmin = ['admin', 'superAdmin', 'Root'].includes(claims.role);
    if (call.method === 'GET' && path === '/v1/devices/discobox/state') {
      api.stateCalls += 1;
      return api.forbidState ? res(403, { detail: 'Missing permission for this device' }) : res(200, api.state);
    }
    if (call.method === 'POST' && path === '/v1/devices/discobox/commands') {
      if (api.commandError) return res(api.commandError, { title: 'x', status: api.commandError, detail: 'refused' });
      const id = api.nextId++;
      api.commands[id] = { step: 0, action: call.body.action };
      return res(202, { id, action: call.body.action, status: 'pending' });
    }
    let m = path.match(/^\/v1\/devices\/discobox\/commands\/(\d+)$/);
    if (call.method === 'GET' && m) {
      const cmd = api.commands[Number(m[1])];
      const status = api.flow[Math.min(cmd.step++, api.flow.length - 1)];
      return res(200, { id: Number(m[1]), action: cmd.action, status, result: status === 'done' || status === 'failed' ? api.result : null });
    }
    if (call.method === 'GET' && path.startsWith('/v1/devices/discobox/commands?')) {
      return isAdmin ? res(200, { items: api.recent, next_before_id: null }) : res(403, { detail: 'Admin only' });
    }
    return res(404, { detail: 'Not Found' });
  };
  return api;
}

async function open({ api = makeApi(), url = SITE, storage = {}, tweak = (h) => h } = {}) {
  const fast = fragment.replace('data-poll-ms="3000"', 'data-poll-ms="40"').replace('data-command-poll-ms="1000"', 'data-command-poll-ms="20"')
    .replace('data-command-timeout-ms="35000"', 'data-command-timeout-ms="600"').replace('data-retry-max-ms="30000"', 'data-retry-max-ms="120"');
  const html = `<!DOCTYPE html><html lang="en"><head><title>Control</title></head><body><main><div class="content card">${tweak(fast)}</div></main></body></html>`;
  const dom = new JSDOM(html, { url, runScripts: 'dangerously', pretendToBeVisual: true,
    beforeParse(window) { window.fetch = api.fetch; for (const [k, v] of Object.entries(storage)) window.sessionStorage.setItem(k, v); } });
  return { dom, api, win: dom.window, doc: dom.window.document, q: (s) => dom.window.document.querySelector(s), qa: (s) => [...dom.window.document.querySelectorAll(s)] };
}

const shown = (el) => { for (let n = el; n && n.nodeType === 1; n = n.parentElement) if (n.hidden) return false; return true; };
async function login(ctx, username = 'alice', password = 'pw') {
  ctx.q('#username').value = username;
  ctx.q('#password').value = password;
  ctx.q('#login-form').dispatchEvent(new ctx.win.Event('submit', { bubbles: true, cancelable: true }));
}
const click = (ctx, el) => el.dispatchEvent(new ctx.win.MouseEvent('click', { bubbles: true, cancelable: true }));
async function loggedIn(t, who = 'alice', opts = {}) {
  const ctx = await open(opts);
  t.after(() => ctx.win.close());
  await login(ctx, who);
  await until(() => shown(ctx.q('#panel')) && ctx.api.stateCalls > 0 && ctx.q('#status-pill').textContent.trim());
  return ctx;
}
const stateCalls = (ctx) => ctx.api.calls.filter((c) => c.url.includes('/state'));

test('shows only the login form at first and calls nothing', async (t) => {
  const ctx = await open(); t.after(() => ctx.win.close());
  assert.ok(shown(ctx.q('#login-form')));
  assert.ok(!shown(ctx.q('#panel')));
  await sleep(100);
  assert.equal(ctx.api.calls.length, 0);
});

test('a wrong password shows an error, keeps no token and clears the password', async (t) => {
  const ctx = await open(); t.after(() => ctx.win.close());
  await login(ctx, 'alice', 'nope');
  await until(() => ctx.q('#login-error').textContent.trim());
  assert.match(ctx.q('#login-error').textContent, /Wrong username or password/);
  assert.equal(ctx.q('#login-error').getAttribute('role'), 'alert');
  assert.equal(ctx.win.sessionStorage.getItem('discobox.token'), null);
  assert.equal(ctx.q('#password').value, '');
  assert.ok(!shown(ctx.q('#panel')));
});

test('logging in posts the credentials to the API, keeps the token for the tab and starts polling with it', async (t) => {
  const ctx = await loggedIn(t);
  const post = ctx.api.calls[0];
  assert.equal(post.url, `${API}/v1/auth/tokens`);
  assert.equal(post.method, 'POST');
  assert.equal(post.headers['content-type'], 'application/json');
  assert.deepEqual(post.body, { username: 'alice', password: 'pw' });
  const token = ctx.win.sessionStorage.getItem('discobox.token');
  assert.ok(token);
  assert.ok(shown(ctx.q('#panel')) && !shown(ctx.q('#login-form')));
  assert.match(ctx.q('#who').textContent, /alice/);
  assert.match(ctx.q('#who').textContent, /user/);
  assert.equal(ctx.q('#password').value, '');
  assert.equal(stateCalls(ctx)[0].headers.authorization, `Bearer ${token}`);
  assert.equal(stateCalls(ctx)[0].url, `${API}/v1/devices/discobox/state`);
});

test('shows what the Discobox reports and enables the controls while it is online', async (t) => {
  const ctx = await loggedIn(t);
  assert.equal(ctx.q('#status-pill').textContent.trim(), 'Online');
  assert.equal(ctx.q('#now-title').textContent, 'Song');
  assert.equal(ctx.q('#now-artist').textContent, 'Band');
  assert.match(ctx.q('#now-track').textContent, /3/);
  assert.equal(ctx.q('#volume').getAttribute('value'), '8');
  assert.equal(ctx.q('#volume').getAttribute('max'), '30');
  assert.match(ctx.q('#party').textContent, /running/i);
  assert.match(ctx.q('#details').textContent, /-50/);
  assert.ok(ctx.qa('button[data-action]').every((b) => !b.disabled));
});

test('an offline Discobox is shown with a word and the controls are switched off', async (t) => {
  const api = makeApi(); api.state = { ...api.state, online: false, age_s: 400 };
  const ctx = await loggedIn(t, 'alice', { api });
  assert.equal(ctx.q('#status-pill').textContent.trim(), 'Offline');
  assert.match(ctx.q('#last-seen').textContent, /last seen/i);
  assert.match(ctx.q('#party').textContent, /^Last reported/);              // old news must not look current
  assert.ok(ctx.q('#now-card').classList.contains('dc-stale'));
  assert.ok(ctx.qa('button[data-action]').every((b) => b.disabled));
});

test('text from the device is never turned into markup', async (t) => {
  const api = makeApi(); api.state.state.title = '<img src=x onerror=window.__pwned=1>'; api.state.state.artist = '<b>bold</b>';
  const ctx = await loggedIn(t, 'alice', { api });
  assert.equal(ctx.qa('img[src="x"]').length, 0);
  assert.equal(ctx.qa('#panel b').length, 0);
  assert.equal(ctx.win.__pwned, undefined);
  assert.equal(ctx.q('#now-title').textContent, '<img src=x onerror=window.__pwned=1>');
});

test('a button sends its command, shows the progress and the result, and refreshes the state', async (t) => {
  const ctx = await loggedIn(t);
  const before = ctx.api.stateCalls;
  click(ctx, ctx.q('button[data-action=next]'));
  await until(() => ctx.api.calls.some((c) => c.method === 'POST' && c.url === `${API}/v1/devices/discobox/commands`));
  const post = ctx.api.calls.find((c) => c.url.endsWith('/commands'));
  assert.deepEqual(post.body, { action: 'next' });
  assert.equal(post.headers['content-type'], 'application/json');
  assert.match(post.headers.authorization, /^Bearer /);
  await until(() => /waiting/i.test(ctx.q('#message').textContent));
  assert.ok(ctx.qa('button[data-action]').every((b) => b.disabled));          // one command at a time
  await until(() => /done/i.test(ctx.q('#message').textContent));
  await until(() => ctx.qa('button[data-action]').every((b) => !b.disabled));
  await until(() => ctx.api.stateCalls > before + 1);
  assert.ok(ctx.api.calls.some((c) => /\/commands\/1$/.test(c.url)));
});

test('every button sends its own action', async (t) => {
  const ctx = await loggedIn(t);
  for (const action of ['start', 'stop', 'prev', 'next', 'quieter', 'louder']) {
    click(ctx, ctx.q(`button[data-action=${action}]`));
    await until(() => ctx.api.calls.some((c) => c.method === 'POST' && c.body && c.body.action === action));
    await until(() => ctx.qa('button[data-action]').every((b) => !b.disabled));
  }
});

test('a failed command shows the reason the Discobox gave', async (t) => {
  const api = makeApi({ flow: ['delivered', 'failed'], result: 'busy' });
  const ctx = await loggedIn(t, 'alice', { api });
  click(ctx, ctx.q('button[data-action=stop]'));
  await until(() => /busy/.test(ctx.q('#message').textContent));
  assert.match(ctx.q('#message').textContent, /could not/i);
});

test('commands nobody picked up or nobody confirmed are reported honestly', async (t) => {
  const expired = await loggedIn(t, 'alice', { api: makeApi({ flow: ['pending', 'expired'] }) });
  click(expired, expired.q('button[data-action]'));
  await until(() => /did not pick this up/i.test(expired.q('#message').textContent));
  const unconfirmed = await loggedIn(t, 'alice', { api: makeApi({ flow: ['delivered', 'unconfirmed'] }) });
  click(unconfirmed, unconfirmed.q('button[data-action]'));
  await until(() => /may or may not/i.test(unconfirmed.q('#message').textContent));
});

test('a command that never finishes stops waiting after the timeout', async (t) => {
  const ctx = await loggedIn(t, 'alice', { api: makeApi({ flow: ['pending'] }) });
  click(ctx, ctx.q('button[data-action=next]'));
  await until(() => /still waiting/i.test(ctx.q('#message').textContent), 3000);
  await until(() => ctx.qa('button[data-action]').every((b) => !b.disabled));
});

test('refusals are explained: read-only, switched off, too many waiting', async (t) => {
  for (const [status, pattern] of [[403, /look but not control/i], [409, /switched off/i], [429, /too many/i]]) {
    const ctx = await loggedIn(t, 'alice', { api: makeApi({ commandError: status }) });
    click(ctx, ctx.q('button[data-action]'));
    await until(() => pattern.test(ctx.q('#message').textContent));
    await until(() => ctx.qa('button[data-action]').every((b) => status === 403 ? b.disabled : !b.disabled));
  }
});

test('an expired login sends you back to the login form and forgets the token', async (t) => {
  const ctx = await loggedIn(t);
  ctx.api.rejectToken = true;
  await until(() => shown(ctx.q('#login-form')));
  assert.match(ctx.q('#login-error').textContent, /login expired/i);
  assert.equal(ctx.win.sessionStorage.getItem('discobox.token'), null);
  assert.ok(!shown(ctx.q('#panel')));
});

test('no access to the device is said plainly', async (t) => {
  const api = makeApi({ forbidState: true });
  const ctx = await open({ api }); t.after(() => ctx.win.close());
  await login(ctx);
  await until(() => /no access to this device/i.test(ctx.q('#message').textContent));
});

test('only Root gets the console, and an empty line is refused before anything is sent', async (t) => {
  const user = await loggedIn(t, 'alice');
  assert.ok(!shown(user.q('#console-form')));
  const root = await loggedIn(t, 'root', { api: makeApi({ result: 'strip set to red' }) });
  assert.ok(shown(root.q('#console-form')));
  root.q('#console-form').dispatchEvent(new root.win.Event('submit', { bubbles: true, cancelable: true }));
  assert.match(root.q('#message').textContent, /type a command/i);
  assert.ok(!root.api.calls.some((c) => c.url.endsWith('/commands') && c.method === 'POST'));
  root.q('#console-line').value = 'lights strip -c red';
  root.q('#console-form').dispatchEvent(new root.win.Event('submit', { bubbles: true, cancelable: true }));
  await until(() => root.api.calls.some((c) => c.body && c.body.action === 'console'));
  assert.deepEqual(root.api.calls.find((c) => c.body && c.body.action === 'console').body, { action: 'console', params: { line: 'lights strip -c red' } });
  await until(() => /strip set to red/.test(root.q('#console-output').textContent));
});

test('admins see the recent commands, plain users never ask for them', async (t) => {
  const admin = await loggedIn(t, 'admin');
  await until(() => admin.qa('#recent tr').length > 0);
  assert.match(admin.q('#recent').textContent, /alice/);
  assert.match(admin.q('#recent').textContent, /next/);
  assert.ok(admin.api.calls.some((c) => c.url === `${API}/v1/devices/discobox/commands?limit=10`));
  const user = await loggedIn(t, 'alice');
  await sleep(100);
  assert.ok(!shown(user.q('#recent-section')));
  assert.ok(!user.api.calls.some((c) => c.url.includes('/commands?')));
});

test('logging out forgets the token and stops polling', async (t) => {
  const ctx = await loggedIn(t);
  click(ctx, ctx.q('#logout'));
  assert.ok(shown(ctx.q('#login-form')) && !shown(ctx.q('#panel')));
  assert.equal(ctx.win.sessionStorage.getItem('discobox.token'), null);
  const count = ctx.api.calls.length;
  await sleep(200);
  assert.equal(ctx.api.calls.length, count);
});

test('a valid token from earlier in the tab is reused, an expired one is not', async (t) => {
  const good = jwt({ sub: '1', username: 'alice', role: 'user', exp: inAnHour() });
  const reuse = await open({ storage: { 'discobox.token': good } }); t.after(() => reuse.win.close());
  await until(() => shown(reuse.q('#panel')) && reuse.api.stateCalls > 0);
  assert.ok(!reuse.api.calls.some((c) => c.url.endsWith('/auth/tokens')));
  const old = jwt({ sub: '1', username: 'alice', role: 'user', exp: Math.floor(Date.now() / 1000) - 5 });
  const expired = await open({ storage: { 'discobox.token': old } }); t.after(() => expired.win.close());
  await sleep(100);
  assert.ok(shown(expired.q('#login-form')) && expired.api.calls.length === 0);
});

test('polling pauses while the tab is hidden and resumes when it is shown', async (t) => {
  const ctx = await loggedIn(t);
  Object.defineProperty(ctx.doc, 'hidden', { configurable: true, get: () => true });
  ctx.doc.dispatchEvent(new ctx.win.Event('visibilitychange'));
  await sleep(80);
  const paused = ctx.api.stateCalls;
  await sleep(200);
  assert.ok(ctx.api.stateCalls <= paused + 1);
  Object.defineProperty(ctx.doc, 'hidden', { configurable: true, get: () => false });
  ctx.doc.dispatchEvent(new ctx.win.Event('visibilitychange'));
  await until(() => ctx.api.stateCalls > paused + 1);
});

test('losing the connection is reported and recovers by itself', async (t) => {
  const ctx = await loggedIn(t);
  ctx.api.fail = true;
  await until(() => /cannot reach/i.test(ctx.q('#message').textContent));
  ctx.api.fail = false;
  await until(() => !/cannot reach/i.test(ctx.q('#message').textContent) && ctx.q('#status-pill').textContent.trim() === 'Online');
});

test('the token and password only ever go to the API, and ?api= is ignored on the real site', async (t) => {
  const ctx = await open({ url: SITE + '?api=https://evil.example' }); t.after(() => ctx.win.close());
  await login(ctx);
  await until(() => ctx.api.stateCalls > 0);
  click(ctx, ctx.q('button[data-action=next]'));
  await until(() => ctx.api.calls.some((c) => c.url.endsWith('/commands')));
  assert.ok(ctx.api.calls.every((c) => c.url.startsWith(API + '/')), ctx.api.calls.map((c) => c.url).join(', '));
});

test('on localhost ?api= points the page at a test server', async (t) => {
  const ctx = await open({ url: 'http://127.0.0.1:8081/control.html?api=http://127.0.0.1:8094' }); t.after(() => ctx.win.close());
  await login(ctx);
  await until(() => ctx.api.stateCalls > 0);
  assert.ok(ctx.api.calls.every((c) => c.url.startsWith('http://127.0.0.1:8094/')));
});

test('labels, live regions and button text are in place', async (t) => {
  const ctx = await open(); t.after(() => ctx.win.close());
  assert.ok(ctx.q('label[for=username]') && ctx.q('label[for=password]'));
  assert.equal(ctx.q('#password').type, 'password');
  assert.equal(ctx.q('#password').getAttribute('autocomplete'), 'current-password');
  assert.equal(ctx.q('#message').getAttribute('aria-live'), 'polite');
  assert.ok(ctx.qa('button').every((b) => b.textContent.trim().length > 0));
  assert.equal(ctx.qa('h1').length, 1);
  assert.ok(ctx.q('meter#volume').getAttribute('aria-label'));
});
