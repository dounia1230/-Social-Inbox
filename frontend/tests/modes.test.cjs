const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const Module = require('node:module');
const { spawnSync } = require('node:child_process');
const ts = require('typescript');
const { NextRequest } = require('next/server');

function load(relative) {
  const filename = path.resolve(__dirname, '..', relative);
  const compiled = ts.transpileModule(fs.readFileSync(filename, 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText;
  const mod = new Module(filename, module);
  mod.filename = filename;
  mod.paths = Module._nodeModulePaths(path.dirname(filename));
  mod._compile(compiled, filename);
  return mod.exports;
}

const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'social-inbox-modes-'));
const root = path.join(temp, 'frontend');
const script = path.join(root, 'scripts', 'prepare.mjs');
const source = path.join(root, 'server', 'api.ts');
const route = path.join(root, 'app', 'api', 'v1', '[...path]', 'route.ts');
const run = (overrides) => {
  const child = spawnSync(process.execPath, [script], { env: { ...process.env, VERCEL: '', SOCIAL_INBOX_SERVER: '', ...overrides }, encoding: 'utf8' });
  assert.equal(child.status, 0, child.stderr);
};

(async () => {
  try {
    fs.mkdirSync(path.dirname(script), { recursive: true });
    fs.mkdirSync(path.dirname(source), { recursive: true });
    fs.copyFileSync(path.resolve(__dirname, '../scripts/prepare.mjs'), script);
    fs.writeFileSync(source, 'checked-in hosted adapter\n');
    run({ VERCEL: '1' });
    assert.equal(fs.readFileSync(route, 'utf8'), 'checked-in hosted adapter\n');
    run({});
    assert.equal(fs.existsSync(route), false);
    run({ SOCIAL_INBOX_SERVER: '1' });
    assert.equal(fs.readFileSync(route, 'utf8'), 'checked-in hosted adapter\n');

    process.env.APP_ADMIN_PASSWORD = 'synthetic-mode-password';
    process.env.GOOGLE_CLIENT_SECRET = 'synthetic-mode-secret';
    delete process.env.NEXT_PUBLIC_API_URL;
    global.window = { location: { origin: 'https://social-inbox.example.test' } };
    const { eventsUrl } = load('lib/api.ts');
    process.env.NEXT_PUBLIC_SOCIAL_INBOX_SERVER = 'false';
    assert.equal(eventsUrl('a b+c'), 'https://social-inbox.example.test/api/v1/events?token=a%20b%2Bc');
    process.env.NEXT_PUBLIC_SOCIAL_INBOX_SERVER = 'true';
    assert.equal(eventsUrl('a b+c'), 'https://social-inbox.example.test/api/v1/events');

    const { GET, POST } = load('server/api.ts');
    const request = (route, options = {}) => new NextRequest('https://social-inbox.example.test' + route, options);
    const login = await POST(request('/api/v1/auth/login', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ email: 'admin@social-inbox.local', password: process.env.APP_ADMIN_PASSWORD }) }));
    assert.equal(login.status, 200);
    const { accessToken } = await login.json();
    const session = login.cookies.get('social_inbox_session');
    assert.equal(session.value, accessToken);
    assert.equal(session.httpOnly, true);
    const cookie = `${session.name}=${session.value}`;
    assert.equal((await GET(request('/api/v1/events'))).status, 401);
    for (const route of ['/api/v1/events', '/api/v1/events/']) {
      const response = await GET(request(route, { headers: { cookie } }));
      assert.equal(response.status, 200);
      assert.equal(response.headers.get('content-type'), 'text/event-stream');
      const reader = response.body.getReader();
      const first = await reader.read();
      assert.equal(new TextDecoder().decode(first.value), ': connected\n\n');
      await reader.cancel();
    }
    const legacy = await GET(request('/api/v1/events?token=' + encodeURIComponent(accessToken)));
    assert.equal(legacy.status, 200);
    await legacy.body.cancel();
    const logout = await POST(request('/api/v1/auth/logout', { method: 'POST', headers: { cookie } }));
    assert.equal(logout.cookies.get('social_inbox_session').maxAge, 0);
    console.log('PASS: Docker and Vercel preparation; gateway query-token vs hosted cookie SSE; trailing slash, logout and secure session cookie.');
  } finally {
    fs.rmSync(temp, { recursive: true, force: true });
  }
})().catch((error) => { console.error(error); process.exitCode = 1; });
