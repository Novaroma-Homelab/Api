// DOM tests for the API homepage (/). Run by tests/test_home_page.py:
// HOME_HTML=<file> OPENAPI_JSON=<file> node --test tests/js/home.test.js
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const { JSDOM } = require('jsdom');

const html = fs.readFileSync(process.env.HOME_HTML, 'utf8');
const spec = JSON.parse(fs.readFileSync(process.env.OPENAPI_JSON, 'utf8'));
const SEASONS = ['standard', 'fruehling', 'sommer', 'herbst', 'winter'];
const monthSeason = () => { const m = new Date().getMonth() + 1; return m >= 3 && m <= 5 ? 'fruehling' : m >= 6 && m <= 8 ? 'sommer' : m >= 9 && m <= 11 ? 'herbst' : 'winter'; };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function open({ cookie = '', offline = false, noSpec = false, custom, healthStatus = 200, parts = 'ok' } = {}) {
  const calls = [];
  const dom = new JSDOM(html, {
    url: 'http://localhost:8080/', runScripts: 'dangerously', pretendToBeVisual: true,
    beforeParse(window) {
      if (cookie) window.document.cookie = cookie;
      window.fetch = async (url) => {
        calls.push(String(url));
        const path = String(url).replace(/^https?:\/\/[^/]+/, '');
        if (offline) throw new TypeError('Failed to fetch');
        const json = (status, body) => ({ ok: status >= 200 && status < 300, status, json: async () => body });
        if (path === '/health') return json(healthStatus, { ok: true });
        if (path === '/v1/health') return json(200, { status: parts });
        if (path === '/openapi.json') return noSpec ? json(500, {}) : json(200, custom || spec);
        return json(404, {});
      };
    },
  });
  const doc = dom.window.document;
  await new Promise((resolve) => {
    if (doc.documentElement.dataset.ready) return resolve();
    doc.addEventListener('home:ready', resolve, { once: true });
    setTimeout(resolve, 3000);
  });
  return { dom, win: dom.window, doc, calls, q: (s) => doc.querySelector(s), qa: (s) => [...doc.querySelectorAll(s)] };
}
const click = (ctx, el) => el.dispatchEvent(new ctx.win.MouseEvent('click', { bubbles: true, cancelable: true }));
const v1Operations = () => Object.entries(spec.paths).filter(([p]) => p.startsWith('/v1/'))
  .reduce((n, [, ops]) => n + Object.keys(ops).filter((m) => ['get', 'post', 'put', 'patch', 'delete', 'head'].includes(m)).length, 0);

test('the page follows the Nova Roma layout: header, rule, content beside the aside, rule, footer', async (t) => {
  const ctx = await open(); t.after(() => ctx.win.close());
  assert.equal(ctx.doc.documentElement.lang, 'en');
  assert.equal(ctx.qa('h1').length, 1);
  const logo = ctx.q('header .website-logo');
  assert.equal(logo.getAttribute('alt'), 'Novaroma Logo');
  assert.equal(logo.getAttribute('src'), '/logo.webp');
  assert.equal(ctx.q('header .site-title').textContent, 'Novaroma-Homelab');
  assert.match(ctx.q('header .website-title').textContent, /JestingDart4369/);
  assert.ok(ctx.q('header + hr.divider-header'));
  assert.ok(ctx.q('main .Hero') && ctx.q('main .info-panel'));
  assert.ok(ctx.q('hr.divider-bottom + footer'));
  assert.match(ctx.q('footer').textContent, /© \d{4} JestingDart4369 • novaroma-homelab\.uk/);
  assert.equal(ctx.q('#year').textContent, String(new Date().getFullYear()));
});

test('the nav points at the public pages and the header button goes to the main site', async (t) => {
  const ctx = await open(); t.after(() => ctx.win.close());
  const hrefs = ctx.qa('#nav-links a').map((a) => a.getAttribute('href'));
  for (const wanted of ['/endpoints', '/docs', '/redoc']) assert.ok(hrefs.includes(wanted), wanted);
  const main = ctx.q('.btn-api');
  assert.equal(main.getAttribute('href'), 'https://novaroma-homelab.uk');
  assert.equal(main.getAttribute('target'), '_blank');
  assert.match(main.getAttribute('rel'), /noopener/);
  for (const a of ctx.qa('a[target=_blank]')) assert.match(a.getAttribute('rel') || '', /noopener/);
});

test('the hero has chips, one headline, a lead and a primary then a secondary button', async (t) => {
  const ctx = await open(); t.after(() => ctx.win.close());
  const chips = ctx.qa('.Hero .Hero-sub').map((c) => c.textContent);
  assert.ok(chips.length >= 2);
  assert.equal(chips[0], chips[0].toLowerCase());
  assert.match(chips[0], / • /);
  assert.ok(chips.some((c) => /^API: api\.novaroma-homelab\.uk$/.test(c)));
  assert.ok(ctx.q('.Hero h1').textContent.trim().length > 10);
  const buttons = ctx.qa('.Hero .Hero-buttons a');
  assert.equal(buttons[0].className, 'btn-primary');
  assert.equal(buttons[0].getAttribute('href'), '/endpoints');
  assert.ok(buttons.slice(1).every((b) => b.className === 'btn-secondary'));
  assert.equal(ctx.qa('.Hero .btn-primary').length, 1);
});

test('no emoji in headings, buttons, tags or chips', async (t) => {
  const ctx = await open(); t.after(() => ctx.win.close());
  const emoji = /[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}\u{FE0F}]/u;
  for (const el of ctx.qa('h1, h2, h3, button, .tag, .Hero-sub, .btn-primary, .btn-secondary, .card-tag')) {
    assert.doesNotMatch(el.textContent, emoji, el.outerHTML.slice(0, 80));
  }
});

test('the API status says Checking first, then Online with the HTTP status, and shows the health of the parts', async (t) => {
  const ctx = await open(); t.after(() => ctx.win.close());
  assert.equal(ctx.q('#status-text').textContent, 'Online — API responding: 200');
  assert.match(ctx.q('#parts-text').textContent, /Parts: ok/);
  assert.equal(ctx.q('#status-text').closest('[aria-live]').getAttribute('aria-live'), 'polite');
  assert.match(html, /id="status-text"[^>]*>Checking\.\.\.</);
  const degraded = await open({ parts: 'degraded' }); t.after(() => degraded.win.close());
  assert.match(degraded.q('#parts-text').textContent, /Parts: degraded/);
});

test('an unreachable API is reported as Offline in words', async (t) => {
  const ctx = await open({ offline: true }); t.after(() => ctx.win.close());
  assert.equal(ctx.q('#status-text').textContent, 'Offline');
  assert.equal(ctx.q('#parts-text').textContent, '');
});

test('the areas are built from the OpenAPI document and link into the endpoint tree', async (t) => {
  const ctx = await open(); t.after(() => ctx.win.close());
  const cards = ctx.qa('#areas-grid .project-card');
  const names = cards.map((c) => c.querySelector('h3').textContent);
  for (const area of ['devices', 'users', 'weather', 'health']) assert.ok(names.includes(area), area);
  assert.deepEqual(names, [...names].sort());
  const devices = cards[names.indexOf('devices')];
  assert.equal(devices.querySelector('a').getAttribute('href'), '/endpoints#/v1/devices');
  const total = cards.reduce((n, c) => n + Number(c.dataset.count), 0);
  assert.equal(total, v1Operations());
  assert.match(devices.textContent, /\d+ endpoints?/);
  assert.match(ctx.q('#areas-intro').textContent, new RegExp(`${v1Operations()} endpoints`));
});

test('if the OpenAPI document cannot be loaded the page says so and still links to the tree', async (t) => {
  const ctx = await open({ noSpec: true }); t.after(() => ctx.win.close());
  assert.equal(ctx.qa('#areas-grid .project-card').length, 0);
  assert.match(ctx.q('#areas-note').textContent, /could not be loaded/i);
  assert.ok(ctx.q('#areas-note a[href="/endpoints"]'));
});

test('text from the OpenAPI document is never turned into markup', async (t) => {
  const evil = { openapi: '3.1.0', info: { title: 't', version: '1' }, paths: {
    '/v1/<img src=x onerror=window.__pwned=1>': { get: { responses: { '200': { description: 'ok' } } } } } };
  const ctx = await open({ custom: evil }); t.after(() => ctx.win.close());
  assert.equal(ctx.qa('img[src="x"]').length, 0);
  assert.equal(ctx.win.__pwned, undefined);
  assert.match(ctx.q('#areas-grid').textContent, /<img src=x onerror=window.__pwned=1>/);
});

test('Standard is the default look; the visible setting changes it and remembers the choice in a cookie', async (t) => {
  const ctx = await open(); t.after(() => ctx.win.close());
  assert.equal(ctx.doc.documentElement.dataset.season, undefined);
  assert.equal(ctx.q('.season-option[data-season=standard]').getAttribute('aria-pressed'), 'true');
  click(ctx, ctx.q('.season-option[data-season=herbst]'));
  assert.equal(ctx.doc.documentElement.dataset.season, 'herbst');
  assert.equal(ctx.q('.season-option[data-season=herbst]').getAttribute('aria-pressed'), 'true');
  assert.equal(ctx.q('.season-option[data-season=standard]').getAttribute('aria-pressed'), 'false');
  assert.equal(ctx.qa('.season-option[aria-pressed=true]').length, 1);
  assert.match(ctx.doc.cookie, /season=herbst/);
  click(ctx, ctx.q('.season-option[data-season=standard]'));
  assert.equal(ctx.doc.documentElement.dataset.season, undefined);
  assert.match(ctx.doc.cookie, /season=standard/);
});

test('a saved season is applied on load and a bad cookie value is ignored', async (t) => {
  const saved = await open({ cookie: 'season=winter' }); t.after(() => saved.win.close());
  assert.equal(saved.doc.documentElement.dataset.season, 'winter');
  assert.equal(saved.q('.season-option[data-season=winter]').getAttribute('aria-pressed'), 'true');
  const bad = await open({ cookie: 'season="><script>x</script>' }); t.after(() => bad.win.close());
  assert.equal(bad.doc.documentElement.dataset.season, undefined);
  assert.equal(bad.q('.season-option[data-season=standard]').getAttribute('aria-pressed'), 'true');
});

test('the footer switch is a real button: five presses switch season mode on and off, and it says so', async (t) => {
  const ctx = await open(); t.after(() => ctx.win.close());
  const sw = ctx.q('button.season-switch');
  assert.equal(sw.tagName, 'BUTTON');
  assert.equal(sw.getAttribute('aria-label'), 'Season mode');
  for (let i = 0; i < 4; i++) click(ctx, sw);
  assert.equal(ctx.doc.documentElement.dataset.season, undefined);
  click(ctx, sw);
  assert.equal(ctx.doc.documentElement.dataset.season, monthSeason());
  assert.match(ctx.q('#season-live').textContent, /season mode on/i);
  assert.match(ctx.doc.cookie, new RegExp(`season=${monthSeason()}`));
  for (let i = 0; i < 5; i++) click(ctx, sw);
  assert.equal(ctx.doc.documentElement.dataset.season, undefined);
  assert.match(ctx.q('#season-live').textContent, /season mode off/i);
});

test('the menu button has a label, keeps aria-expanded in step and closes with Escape', async (t) => {
  const ctx = await open(); t.after(() => ctx.win.close());
  const burger = ctx.q('button.hamburger-menu');
  assert.ok(burger.getAttribute('aria-label'));
  assert.equal(burger.getAttribute('aria-expanded'), 'false');
  assert.equal(burger.getAttribute('aria-controls'), 'nav-links');
  click(ctx, burger);
  assert.equal(burger.getAttribute('aria-expanded'), 'true');
  assert.ok(ctx.q('#nav-links').classList.contains('open'));
  ctx.doc.dispatchEvent(new ctx.win.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
  assert.equal(burger.getAttribute('aria-expanded'), 'false');
  assert.ok(!ctx.q('#nav-links').classList.contains('open'));
});

test('the public pages are listed as service cards with their full address', async (t) => {
  const ctx = await open(); t.after(() => ctx.win.close());
  const cards = ctx.qa('.services-section .service-card');
  const urls = cards.map((c) => c.querySelector('.endpoint-url').textContent);
  for (const wanted of ['https://api.novaroma-homelab.uk/endpoints', 'https://api.novaroma-homelab.uk/docs', 'https://api.novaroma-homelab.uk/redoc']) assert.ok(urls.includes(wanted), wanted);
  assert.ok(cards.every((c) => c.querySelector('a.btn-secondary')));
});

test('the quick start shows a login and a call with placeholders, never a real secret', async (t) => {
  const ctx = await open(); t.after(() => ctx.win.close());
  const code = ctx.qa('pre code').map((c) => c.textContent).join('\n');
  assert.match(code, /\/v1\/auth\/tokens/);
  assert.match(code, /Authorization: Bearer/);
  assert.match(code, /YOUR_USERNAME/);
  assert.doesNotMatch(code, /eyJ[A-Za-z0-9_-]{10,}/);
});

test('the skip link comes first and the other landmarks are labelled', async (t) => {
  const ctx = await open(); t.after(() => ctx.win.close());
  const first = ctx.q('a');
  assert.equal(first.getAttribute('href'), '#content');
  assert.ok(ctx.q('main#content'));
  assert.ok(ctx.q('nav[aria-label]'));
  assert.ok(ctx.qa('button').every((b) => (b.textContent.trim() || b.getAttribute('aria-label'))));
  assert.ok(ctx.qa('aside').length >= 1 && ctx.q('aside.info-panel').getAttribute('aria-label'));
});
