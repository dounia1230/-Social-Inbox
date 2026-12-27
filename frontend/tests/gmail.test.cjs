const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const Module = require('node:module');
const ts = require('typescript');
const { NextRequest } = require('next/server');

const filename = path.resolve(__dirname, '../server/api.ts');
const compiled = ts.transpileModule(fs.readFileSync(filename, 'utf8'), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText;
const app = new Module(filename, module);
app.filename = filename;
app.paths = Module._nodeModulePaths(path.dirname(filename));
app._compile(compiled, filename);
const { GET, POST } = app.exports;

process.env.APP_ADMIN_PASSWORD = 'synthetic-unit-password';
process.env.GOOGLE_CLIENT_ID = 'synthetic-client';
process.env.GOOGLE_CLIENT_SECRET = 'synthetic-secret';
process.env.GMAIL_ACCOUNT = 'owner@example.com';
process.env.GOOGLE_REDIRECT_URI = 'https://social-inbox.example.test/api/v1/integrations/gmail/callback';
process.env.VERCEL = '1';

let mode = 'temporary';
let sent = null;
const json = (data, status = 200) => new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } });
global.fetch = async (url, init = {}) => {
  const u = new URL(url);
  if (u.hostname === 'oauth2.googleapis.com') {
    if (mode === 'invalid_client') return json({ error: 'invalid_client' }, 400);
    if (mode === 'invalid_grant') return json({ error: 'invalid_grant' }, 400);
    return json({ access_token: 'synthetic-access', expires_in: 3600, ...(mode === 'refresh' ? { refresh_token: 'synthetic-refresh' } : {}) });
  }
  if (u.hostname !== 'gmail.googleapis.com') throw new Error(`Unexpected network request: ${url}`);
  assert.match(String(init.headers?.Authorization), /^Bearer synthetic-access$/);
  if (u.pathname.endsWith('/profile')) {
    if (mode === 'disabled') return json({ error: { code: 403, message: 'Gmail API has not been used in project 123 before or it is disabled.', errors: [{ reason: 'accessNotConfigured' }] } }, 403);
    if (mode === 'scope') return json({ error: { code: 403, message: 'Request had insufficient authentication scopes.', errors: [{ reason: 'insufficientPermissions' }] } }, 403);
    return json({ emailAddress: mode === 'wrong' ? 'other@example.com' : 'owner@example.com' });
  }
  if (u.pathname.endsWith('/messages') && init.method !== 'POST') return json({ messages: [{ id: mode === 'application' ? 'synthetic-application' : 'synthetic-message' }] });
  if (u.pathname.endsWith('/messages/synthetic-application')) return json({
    threadId: 'synthetic-application-thread', internalDate: String(Date.now()),
    payload: { mimeType: 'text/html', headers: [
      { name: 'From', value: 'BOgy <sender@example.invalid>' }, { name: 'Subject', value: 'Application for Analytics Manager' },
    ], body: { data: Buffer.from('<div>Dear Hiring Team at Yassir, I am writing to express my interest in the Analytics Manager position at Yassir. With five years of hands-on experience in data analysis, machine learning, and business intelligence tools, I am eager to contribute to your data-driven growth.</div><div>My technical toolkit includes advanced SQL, Power BI, and Tableau. I am particularly excited about shaping analytics strategy for ride-hailing, delivery, and fintech verticals. I would welcome the opportunity to discuss how my skills align with your mission.</div><div>Sincerely,<br>Adam Aghzaf adam@example.invalid +212 600 000 000<br><a href="https://example.invalid/approve?token=synthetic">Approve &amp; Send Application</a></div>').toString('base64url') } },
  });
  if (u.pathname.endsWith('/messages/synthetic-message')) return json({
    threadId: 'synthetic-thread', internalDate: String(Date.now()),
    payload: { mimeType: 'text/plain', headers: [
      { name: 'From', value: 'Client <client@example.com>' }, { name: 'Subject', value: 'Ma commande' },
      { name: 'Message-ID', value: '<message@example.com>' },
    ], body: { data: Buffer.from('Bonjour, où en est ma commande ?').toString('base64url') } },
  });
  if (u.pathname.endsWith('/messages/send')) { sent = JSON.parse(init.body); return json({ id: 'synthetic-sent', threadId: 'synthetic-thread' }); }
  throw new Error(`Unexpected Gmail request: ${url}`);
};

const req = (route, options = {}) => new NextRequest('https://social-inbox.example.test' + route, options);
const call = (route, options = {}) => GET(req(route, options));
const post = (route, options = {}) => POST(req(route, { method: 'POST', ...options }));
const cookie = (response, name) => response.cookies.get(name);
const pair = (item) => `${item.name}=${item.value}`;
const reason = (response) => new URL(response.headers.get('location')).searchParams.get('reason');
const status = (response) => new URL(response.headers.get('location')).searchParams.get('gmail');
const body = (value) => ({ 'content-type': 'application/json' });

(async () => {
  const login = await post('/api/v1/auth/login', { headers: body(), body: JSON.stringify({ email: 'admin@social-inbox.local', password: process.env.APP_ADMIN_PASSWORD }) });
  assert.equal(login.status, 200);
  const token = (await login.json()).accessToken;
  const auth = { Authorization: `Bearer ${token}` };
  const start = async () => {
    const response = await call('/api/v1/integrations/gmail/start', { headers: auth });
    assert.equal(response.status, 200);
    const oauth = cookie(response, 'social_inbox_gmail_oauth');
    assert.equal(oauth.secure, true);
    assert.equal(oauth.httpOnly, true);
    assert.equal(oauth.sameSite, 'lax');
    const url = new URL((await response.json()).url);
    assert.equal(url.searchParams.get('code_challenge_method'), 'S256');
    return { oauth, state: url.searchParams.get('state') };
  };
  const callback = async (setup, extra = {}) => call(`/api/v1/integrations/gmail/callback?code=synthetic-code&state=${setup.state}`, { headers: { cookie: pair(setup.oauth), ...extra } });

  const temporary = await callback(await start());
  assert.equal(status(temporary), 'connected');
  assert.equal(reason(temporary), 'temporary');
  const gmail = cookie(temporary, 'social_inbox_gmail');
  assert.ok(gmail.value.startsWith('v1.'));
  assert.equal(gmail.secure, true);
  const gmailHeader = { ...auth, cookie: pair(gmail) };
  const channel = (await (await call('/api/v1/channels', { headers: gmailHeader })).json()).find((item) => item.type === 'email');
  assert.equal(channel.status, 'connected');
  assert.equal(channel.account, 'owner@example.com');

  const messages = await call('/api/v1/messages', { headers: gmailHeader });
  const list = await messages.json();
  assert.equal(list.items[0].id, 'm_gm_synthetic-message');
  const state = cookie(messages, 'social_inbox_vercel_demo');
  const stateHeader = { ...gmailHeader, cookie: `${pair(gmail)}; ${pair(state)}` };
  const reply = await post('/api/v1/messages/m_gm_synthetic-message/reply', { headers: { ...stateHeader, ...body() }, body: JSON.stringify({ text: 'Bonjour, nous vérifions.' }) });
  assert.equal(reply.status, 200);
  assert.equal((await reply.json()).status, 'sent');
  assert.equal(sent.threadId, 'synthetic-thread');
  const raw = Buffer.from(sent.raw, 'base64url').toString('utf8');
  assert.match(raw, /To: client@example.com/);
  assert.match(raw, /In-Reply-To: <message@example.com>/);
  assert.match(raw, /References: <message@example.com>/);
  assert.ok(Buffer.from(raw.split('\r\n\r\n')[1].replace(/\r\n/g, ''), 'base64').toString('utf8').includes('nous vérifions'));

  mode = 'application';
  const applicationList = await call('/api/v1/messages', { headers: gmailHeader });
  assert.equal(applicationList.status, 200);
  assert.equal((await applicationList.json()).items[0].id, 'm_gm_synthetic-application');
  const applicationState = cookie(applicationList, 'social_inbox_vercel_demo');
  const applicationDetail = await call('/api/v1/messages/m_gm_synthetic-application', { headers: { ...gmailHeader, cookie: `${pair(gmail)}; ${pair(applicationState)}` } });
  assert.equal(applicationDetail.status, 200);
  const application = await applicationDetail.json();
  assert.equal(application.language, 'en');
  assert.equal(application.contact.name, 'Adam Aghzaf');
  assert.equal(application.analysis.category.id, 'question');
  assert.match(application.draft.text, /Dear Adam,/);
  assert.match(application.draft.text, /Analytics Manager position at Yassir/);
  assert.doesNotMatch(application.draft.text, /Bonjour|commande|BOgy|token|example\.invalid/i);

  mode = 'refresh';
  const refreshed = await callback(await start());
  assert.equal(status(refreshed), 'connected');
  assert.equal(reason(refreshed), null);
  assert.ok(cookie(refreshed, 'social_inbox_gmail'));

  for (const [value, expected] of [['disabled', 'gmail_api_disabled'], ['scope', 'gmail_scope'], ['wrong', 'oauth_account'], ['invalid_client', 'gmail_client'], ['invalid_grant', 'gmail_code']]) {
    mode = value;
    const response = await callback(await start());
    assert.equal(status(response), 'error');
    assert.equal(reason(response), expected);
  }
  mode = 'temporary';
  assert.equal(reason(await call('/api/v1/integrations/gmail/callback?code=synthetic-code&state=wrong')), 'oauth_state');
  assert.equal(reason(await call('/api/v1/integrations/gmail/callback?error=access_denied')), 'oauth_denied');
  console.log('PASS: secure OAuth/PKCE; temporary and refresh-token connections; connected channel; Gmail import; threaded reply; account, token, scope, API-disabled and OAuth-state diagnostics. All Gmail requests were mocked.');
})().catch((error) => { console.error(error); process.exitCode = 1; });
