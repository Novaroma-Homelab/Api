// DOM tests for the endpoint tree page (/endpoints). Run by tests/test_endpoints_page.py with the page HTML and the
// app's real /openapi.json: ENDPOINTS_HTML=<file> OPENAPI_JSON=<file> node --test tests/js/endpoints.test.js
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const { JSDOM } = require('jsdom');

const html = fs.readFileSync(process.env.ENDPOINTS_HTML, 'utf8');
const spec = JSON.parse(fs.readFileSync(process.env.OPENAPI_JSON, 'utf8'));

async function open({ hash = '', spec: custom, failFetch = false, cookie = '' } = {}) {
  const dom = new JSDOM(html, {
    url: 'http://localhost:8080/endpoints' + hash,
    runScripts: 'dangerously',
    pretendToBeVisual: true,
    beforeParse(window) {
      if (cookie) window.document.cookie = cookie;
      window.fetch = async () => {
        if (failFetch) throw new Error('offline');
        return { ok: true, status: 200, json: async () => custom || spec };
      };
    },
  });
  const doc = dom.window.document;
  await new Promise((resolve) => {
    if (doc.documentElement.dataset.ready) return resolve();
    doc.addEventListener('endpoints:ready', resolve, { once: true });
    setTimeout(resolve, 3000);
  });
  return dom;
}

const q = (dom, selector) => dom.window.document.querySelector(selector);
const qa = (dom, selector) => [...dom.window.document.querySelectorAll(selector)];
const item = (dom, path) => q(dom, `[role=treeitem][data-path="${path}"]`);
const shown = (el) => { for (let n = el; n && n.nodeType === 1; n = n.parentElement) if (n.hidden) return false; return true; };
const visiblePaths = (dom) => qa(dom, '[role=treeitem]').filter(shown).map((li) => li.dataset.path);
const row = (li) => li.querySelector(':scope > .row');
const click = (dom, el) => el.dispatchEvent(new dom.window.MouseEvent('click', { bubbles: true, cancelable: true }));
const press = (dom, el, key) => el.dispatchEvent(new dom.window.KeyboardEvent('keydown', { key, bubbles: true, cancelable: true }));
const type = (dom, el, value) => { el.value = value; el.dispatchEvent(new dom.window.Event('input', { bubbles: true })); };
const focused = (dom) => dom.window.document.activeElement;

test('renders the v1 tree with only the first level open and no deprecated paths', async () => {
  const dom = await open();
  assert.ok(q(dom, '[role=tree]'));
  assert.equal(item(dom, '/v1').getAttribute('aria-expanded'), 'true');
  assert.ok(visiblePaths(dom).includes('/v1/devices'));
  assert.ok(!visiblePaths(dom).includes('/v1/devices/{slug}'));            // second level is collapsed
  assert.ok(!visiblePaths(dom).includes('/') && !visiblePaths(dom).some((p) => p === '/weather'));
  assert.ok(Number(item(dom, '/v1').querySelector(':scope > .row .count').textContent) > 50);
});

test('the twisty opens and closes a branch', async () => {
  const dom = await open();
  const devices = item(dom, '/v1/devices');
  assert.equal(devices.getAttribute('aria-expanded'), 'false');
  click(dom, row(devices).querySelector('.twisty'));
  assert.equal(devices.getAttribute('aria-expanded'), 'true');
  assert.ok(visiblePaths(dom).includes('/v1/devices/{slug}'));
  click(dom, row(devices).querySelector('.twisty'));
  assert.equal(devices.getAttribute('aria-expanded'), 'false');
  assert.ok(!visiblePaths(dom).includes('/v1/devices/{slug}'));
});

test('selecting a node shows its operations with method, role and a docs link', async () => {
  const dom = await open();
  click(dom, row(item(dom, '/v1/devices')));
  assert.equal(item(dom, '/v1/devices').getAttribute('aria-selected'), 'true');
  const detail = q(dom, '#detail');
  assert.match(detail.textContent, /\/v1\/devices/);
  const post = detail.querySelector('.op[data-method=post]');
  const get = detail.querySelector('.op[data-method=get]');
  assert.ok(post && get);
  assert.match(post.querySelector('.role').textContent, /admin/i);
  assert.match(get.querySelector('.role').textContent, /logged-in user/i);
  assert.match(post.querySelector('a.docs').getAttribute('href'), /^\/docs#\/devices\//);
  assert.equal(qa(dom, '[role=treeitem][aria-selected=true]').length, 1);
});

test('the sync endpoint is for devices and its body and responses are described', async () => {
  const dom = await open({ hash: '#/v1/devices/{slug}/sync' });
  const detail = q(dom, '#detail');
  assert.match(detail.querySelector('.op[data-method=post] .role').textContent, /device token/i);
  const text = detail.textContent;
  for (const field of ['state', 'health', 'config', 'results']) assert.match(text, new RegExp(field));
  assert.match(text, /ok \| warning \| error \| killed/);
  assert.match(text, /slug/);
  const codes = [...detail.querySelectorAll('.op li code')].map((code) => code.textContent);
  assert.ok(codes.includes('200') && codes.includes('422'));
});

test('a deep link selects the node and opens its parents; selecting updates the link', async () => {
  const dom = await open({ hash: '#/v1/devices/{slug}/commands' });
  assert.equal(item(dom, '/v1/devices/{slug}/commands').getAttribute('aria-selected'), 'true');
  assert.equal(item(dom, '/v1/devices').getAttribute('aria-expanded'), 'true');
  assert.equal(item(dom, '/v1/devices/{slug}').getAttribute('aria-expanded'), 'true');
  click(dom, row(item(dom, '/v1/health')));
  assert.equal(decodeURIComponent(dom.window.location.hash), '#/v1/health');
});

test('keyboard: arrows move, open and close; Enter selects; Home and End jump', async () => {
  const dom = await open();
  const tabbable = qa(dom, '[role=treeitem][tabindex="0"]');
  assert.equal(tabbable.length, 1);
  tabbable[0].focus();
  press(dom, focused(dom), 'ArrowDown');
  const first = focused(dom);
  assert.ok(first.dataset.path.startsWith('/v1/'));
  const devices = item(dom, '/v1/devices');
  devices.focus();
  press(dom, devices, 'ArrowRight');
  assert.equal(devices.getAttribute('aria-expanded'), 'true');
  press(dom, devices, 'ArrowRight');
  assert.equal(focused(dom).dataset.path.startsWith('/v1/devices/'), true);   // already open: go to the first child
  press(dom, focused(dom), 'ArrowLeft');
  assert.equal(focused(dom).dataset.path, '/v1/devices');                      // leaf or closed: go to the parent
  press(dom, devices, 'ArrowLeft');
  assert.equal(devices.getAttribute('aria-expanded'), 'false');
  press(dom, devices, 'Enter');
  assert.equal(devices.getAttribute('aria-selected'), 'true');
  press(dom, devices, 'End');
  assert.equal(focused(dom).dataset.path, visiblePaths(dom).at(-1));
  press(dom, focused(dom), 'Home');
  assert.equal(focused(dom).dataset.path, '/v1');
});

test('search filters by path, summary and description, and opens the matching branches', async () => {
  const dom = await open();
  const search = q(dom, '#search');
  type(dom, search, 'tokens');
  assert.ok(visiblePaths(dom).includes('/v1/devices/{slug}/tokens'));
  assert.ok(!visiblePaths(dom).includes('/v1/weather/current'));
  assert.equal(item(dom, '/v1/devices').getAttribute('aria-expanded'), 'true');
  type(dom, search, 'Command Log');                                            // a summary, not a path
  assert.ok(visiblePaths(dom).includes('/v1/devices/{slug}/commands'));
  type(dom, search, 'zzzz-nothing');
  assert.ok(!shown(q(dom, '#empty')) === false);
  assert.match(q(dom, '#empty').textContent, /No endpoints match/);
  type(dom, search, '');
  assert.ok(!visiblePaths(dom).includes('/v1/devices/{slug}/tokens'));          // back to the manual state
  assert.ok(visiblePaths(dom).includes('/v1/weather'));
  assert.ok(shown(q(dom, '#empty')) === false);
});

test('method buttons keep only branches that have that method', async () => {
  const dom = await open();
  const post = q(dom, '#methods button[data-method=POST]');
  assert.equal(post.getAttribute('aria-pressed'), 'false');
  click(dom, post);
  assert.equal(post.getAttribute('aria-pressed'), 'true');
  assert.ok(visiblePaths(dom).includes('/v1/auth/tokens'));
  assert.ok(!visiblePaths(dom).includes('/v1/weather/current'));
  click(dom, post);
  assert.equal(post.getAttribute('aria-pressed'), 'false');
  assert.ok(visiblePaths(dom).includes('/v1/weather'));
});

test('deprecated paths are hidden until asked for, then point to their replacement', async () => {
  const dom = await open();
  const toggle = q(dom, '#show-deprecated');
  toggle.checked = true;
  toggle.dispatchEvent(new dom.window.Event('change', { bubbles: true }));
  assert.ok(item(dom, '/weather'));
  click(dom, row(item(dom, '/weather')));
  const text = q(dom, '#detail').textContent;
  assert.match(text, /Deprecated/);
  assert.match(text, /Use instead/);
  assert.match(text, /\/v1\/weather\/current/);
  click(dom, q(dom, '#detail a.successor'));
  assert.equal(item(dom, '/v1/weather/current').getAttribute('aria-selected'), 'true');
});

test('expand all and collapse all', async () => {
  const dom = await open();
  click(dom, q(dom, '#expand-all'));
  assert.ok(visiblePaths(dom).includes('/v1/devices/{slug}/commands/{command_id}'));
  click(dom, q(dom, '#collapse-all'));
  assert.ok(!visiblePaths(dom).includes('/v1/devices/{slug}'));
  assert.equal(item(dom, '/v1').getAttribute('aria-expanded'), 'true');          // the roots stay open
});

test('labels, roles and the live region are in place', async () => {
  const dom = await open();
  assert.ok(q(dom, '[role=tree]').getAttribute('aria-label'));
  assert.ok(q(dom, 'label[for=search]'));
  assert.equal(q(dom, '#detail').getAttribute('aria-live'), 'polite');
  assert.ok(qa(dom, 'button').every((b) => b.textContent.trim().length > 0 || b.getAttribute('aria-label')));   // an accessible name
  assert.equal(q(dom, 'html').getAttribute('lang'), 'en');
  assert.equal(qa(dom, 'h1').length, 1);
});

test('text from the spec is never turned into markup', async () => {
  const evil = { openapi: '3.1.0', info: { title: 't', version: '1' }, paths: { '/v1/x': { get: {
    summary: '<img src=x onerror=window.__pwned=1>', description: '<script>window.__pwned=2</script>', tags: ['t'],
    operationId: 'x', responses: { '200': { description: '<b>ok</b>' } } } } } };
  const dom = await open({ spec: evil });
  click(dom, row(item(dom, '/v1/x')));
  assert.equal(qa(dom, 'img[src="x"]').length, 0);
  assert.equal(qa(dom, '#detail b').length, 0);
  assert.equal(dom.window.__pwned, undefined);
  assert.match(q(dom, '#detail').textContent, /<img src=x onerror=window.__pwned=1>/);
});

test('a failed load is reported, not silent', async () => {
  const dom = await open({ failFetch: true });
  assert.ok(shown(q(dom, '#error')));
  assert.equal(q(dom, '#error').getAttribute('role'), 'alert');
  assert.match(q(dom, '#error').textContent, /Could not load/);
});

const miniSpec = (op) => ({ openapi: '3.1.0', info: { title: 't', version: '1' },
  paths: { '/v1/things/{id}': { get: { summary: 'Get Thing', tags: ['things'], operationId: 'get_thing', responses: { '200': { description: 'ok' } }, ...op } } } });

test('text between backticks is shown as code, without ever becoming markup', async () => {
  const dom = await open({ spec: miniSpec({ description: 'Send `Authorization: Bearer x` and `<b>no</b>` too.' }) });
  click(dom, row(item(dom, '/v1/things/{id}')));
  const codes = qa(dom, '#detail .description code').map((c) => c.textContent);
  assert.deepEqual(codes, ['Authorization: Bearer x', '<b>no</b>']);
  assert.equal(qa(dom, '#detail b').length, 0);
  assert.doesNotMatch(q(dom, '#detail .description').textContent, /`/);
});

test('a table without any descriptions has no empty Description column', async () => {
  const bare = miniSpec({ parameters: [{ name: 'id', in: 'path', required: true, schema: { type: 'string' } }] });
  const dom = await open({ spec: bare });
  click(dom, row(item(dom, '/v1/things/{id}')));
  assert.deepEqual(qa(dom, '#detail th').map((th) => th.textContent), ['Name', 'In', 'Type', 'Required']);
  const described = miniSpec({ parameters: [{ name: 'id', in: 'path', required: true, description: 'The thing', schema: { type: 'string' } }] });
  const dom2 = await open({ spec: described });
  click(dom2, row(item(dom2, '/v1/things/{id}')));
  assert.ok(qa(dom2, '#detail th').map((th) => th.textContent).includes('Description'));
  assert.match(q(dom2, '#detail').textContent, /The thing/);
});

test('Standard is the default look; the season comes from the shared cookie, never from the month', async () => {
  const plain = await open();
  assert.equal(plain.window.document.documentElement.getAttribute('data-season'), null);
  assert.equal(plain.window.document.body.className, '');
  const pressed = qa(plain, '.season-option[aria-pressed=true]').map((b) => b.dataset.season);
  assert.deepEqual(pressed, ['standard']);
  const saved = await open({ cookie: 'season=herbst' });
  assert.equal(saved.window.document.documentElement.getAttribute('data-season'), 'herbst');
  assert.deepEqual(qa(saved, '.season-option[aria-pressed=true]').map((b) => b.dataset.season), ['herbst']);
  const bad = await open({ cookie: 'season=<script>' });
  assert.equal(bad.window.document.documentElement.getAttribute('data-season'), null);
});

test('choosing a season sets the cookie the other pages read; Standard removes the attribute', async () => {
  const dom = await open();
  click(dom, q(dom, '.season-option[data-season=winter]'));
  assert.equal(dom.window.document.documentElement.getAttribute('data-season'), 'winter');
  assert.match(dom.window.document.cookie, /season=winter/);
  click(dom, q(dom, '.season-option[data-season=standard]'));
  assert.equal(dom.window.document.documentElement.getAttribute('data-season'), null);
});

test('five presses on the footer switch toggle season mode and announce it', async () => {
  const dom = await open();
  for (let i = 0; i < 5; i++) click(dom, q(dom, '.season-switch'));
  assert.ok(dom.window.document.documentElement.getAttribute('data-season'));
  assert.match(q(dom, '#season-live').textContent, /Season mode on/);
  for (let i = 0; i < 5; i++) click(dom, q(dom, '.season-switch'));
  assert.equal(dom.window.document.documentElement.getAttribute('data-season'), null);
  assert.match(q(dom, '#season-live').textContent, /Season mode off/);
});

test('has a skip link, a labelled main landmark and a hamburger that tracks aria-expanded', async () => {
  const dom = await open();
  assert.equal(q(dom, '.skip-link').getAttribute('href'), '#content');
  assert.ok(q(dom, 'main#content'));
  const burger = q(dom, '.hamburger-menu');
  assert.equal(burger.getAttribute('aria-expanded'), 'false');
  click(dom, burger);
  assert.equal(burger.getAttribute('aria-expanded'), 'true');
  press(dom, dom.window.document, 'Escape');
  assert.equal(burger.getAttribute('aria-expanded'), 'false');
});
