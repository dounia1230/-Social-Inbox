const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const Module = require('node:module');
const crypto = require('node:crypto');
const ts = require('typescript');
const { NextRequest } = require('next/server');

const filename = path.resolve(__dirname, '../server/api.ts');
const compiled = ts.transpileModule(fs.readFileSync(filename, 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const app = new Module(filename, module);
app.filename = filename;
app.paths = Module._nodeModulePaths(path.dirname(filename));
app._compile(compiled, filename);
const { GET, POST } = app.exports;

process.env.APP_ADMIN_PASSWORD = 'synthetic-multi-password';
process.env.GOOGLE_CLIENT_ID = 'synthetic-client';
process.env.GOOGLE_CLIENT_SECRET = 'synthetic-multi-secret';
process.env.GMAIL_ACCOUNT = 'first@example.com, second@example.com';
process.env.GOOGLE_REDIRECT_URI = 'https://social-inbox.example.test/api/v1/integrations/gmail/callback';
process.env.VERCEL = '1';

const accounts = { first: 'first@example.com', second: 'second@example.com', wrong: 'wrong@example.com' };
const byToken = { 'token-first': 'first', 'token-second': 'second', 'token-wrong': 'wrong' };
let sent = null;
const json = (data, status = 200) => new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } });
global.fetch = async (url, init = {}) => {
  const u = new URL(url);
  if (u.hostname === 'oauth2.googleapis.com') {
    const code = new URLSearchParams(init.body).get('code');
    if (!accounts[code]) throw new Error('Unexpected OAuth code');
    return json({ access_token: `token-${code}`, expires_in: 3600, ...(code === 'first' ? { refresh_token: 'refresh-first' } : {}) });
  }
  if (u.hostname !== 'gmail.googleapis.com') throw new Error(`Unexpected external request: ${url}`);
  const token = String(init.headers?.Authorization || '').replace(/^Bearer /, '');
  const who = byToken[token];
  assert.ok(who, `Unexpected Gmail token ${token}`);
  if (u.pathname.endsWith('/profile')) return json({ emailAddress: accounts[who] });
  if (u.pathname.endsWith('/messages') && init.method !== 'POST') return json({ messages: [{ id: 'shared-id' }] });
  if (u.pathname.endsWith('/messages/shared-id')) return json({ threadId: `thread-${who}`, internalDate: String(Date.now()), payload: { mimeType: 'text/plain', headers: [{ name: 'From', value: `Sender <sender-${who}@example.com>` }, { name: 'Subject', value: `Message ${who}` }, { name: 'Message-ID', value: `<${who}@example.com>` }], body: { data: Buffer.from(`Hello, this is a message for ${who}.`).toString('base64url') } } });
  if (u.pathname.endsWith('/messages/send')) { sent = { token, body: JSON.parse(init.body) }; return json({ id: `sent-${who}`, threadId: `thread-${who}` }); }
  throw new Error(`Unexpected Gmail request: ${url}`);
};

const req = (route, options = {}) => new NextRequest('https://social-inbox.example.test' + route, options);
const get = (route, options = {}) => GET(req(route, options));
const post = (route, options = {}) => POST(req(route, { method: 'POST', ...options }));
const cookie = (response, name) => response.cookies.get(name);
const pair = (item) => `${item.name}=${item.value}`;
const reason = (response) => new URL(response.headers.get('location')).searchParams.get('reason');
const status = (response) => new URL(response.headers.get('location')).searchParams.get('gmail');
const hash = (value) => crypto.createHash('sha256').update(value).digest('hex').slice(0, 12);

(async () => {
  const login = await post('/api/v1/auth/login', { headers: { 'content-type': 'application/json' }, body: JSON.stringify({ email: 'admin@social-inbox.local', password: process.env.APP_ADMIN_PASSWORD }) });
  assert.equal(login.status, 200);
  const token = (await login.json()).accessToken;
  const auth = { Authorization: `Bearer ${token}` };
  const start = async (account) => {
    const response = await get('/api/v1/integrations/gmail/start' + (account ? `?account=${encodeURIComponent(account)}` : ''), { headers: auth });
    assert.equal(response.status, 200);
    const url = new URL((await response.json()).url);
    assert.match(url.searchParams.get('prompt'), /select_account/);
    if (account) assert.equal(url.searchParams.get('login_hint'), account);
    return { oauth: cookie(response, 'social_inbox_gmail_oauth'), state: url.searchParams.get('state') };
  };
  const callback = async (setup, code, gmail) => get(`/api/v1/integrations/gmail/callback?code=${code}&state=${setup.state}`, { headers: { cookie: [pair(setup.oauth), ...(gmail ? [pair(gmail)] : [])].join('; ') } });

  const deniedStart = await get(`/api/v1/integrations/gmail/start?account=${encodeURIComponent(accounts.wrong)}`, { headers: auth });
  assert.equal(deniedStart.status, 422);
  assert.equal((await deniedStart.json()).detail, 'gmail_account_not_allowed');

  const first = await callback(await start(accounts.first), 'first');
  assert.equal(status(first), 'connected');
  assert.equal(reason(first), null);
  const firstCookie = cookie(first, 'social_inbox_gmail');
  assert.ok(firstCookie.value.startsWith('v1.'));

  const second = await callback(await start(accounts.second), 'second', firstCookie);
  assert.equal(status(second), 'connected');
  assert.equal(reason(second), 'temporary');
  const both = cookie(second, 'social_inbox_gmail');
  assert.ok(both.value.startsWith('v1.'));
  const gmailHeader = { ...auth, cookie: pair(both) };

  const channel = (await (await get('/api/v1/channels', { headers: gmailHeader })).json()).find((row) => row.id === 'ch_email');
  assert.equal(channel.status, 'connected');
  assert.deepEqual(channel.gmailAccounts.configured, [accounts.first, accounts.second]);
  assert.deepEqual(channel.gmailAccounts.connected, [accounts.first, accounts.second]);
  assert.match(channel.account, /first@example\.com/);
  assert.match(channel.account, /second@example\.com/);

  const wrong = await callback(await start(), 'wrong', both);
  assert.equal(status(wrong), 'error');
  assert.equal(reason(wrong), 'oauth_account');
  assert.equal(cookie(wrong, 'social_inbox_gmail'), undefined);

  const messages = await get('/api/v1/messages', { headers: gmailHeader });
  assert.equal(messages.status, 200);
  const rows = (await messages.json()).items;
  assert.equal(rows.length, 2);
  const firstId = `m_gm_${hash(accounts.first)}_shared-id`;
  const secondId = `m_gm_${hash(accounts.second)}_shared-id`;
  assert.ok(rows.some((row) => row.id === firstId));
  assert.ok(rows.some((row) => row.id === secondId));
  const state = cookie(messages, 'social_inbox_vercel_demo');
  const stateHeader = { ...auth, cookie: `${pair(both)}; ${pair(state)}` };

  const reply = await post(`/api/v1/messages/${secondId}/reply`, { headers: { ...stateHeader, 'content-type': 'application/json' }, body: JSON.stringify({ text: 'Hello, this is a mocked reply.' }) });
  assert.equal(reply.status, 200);
  assert.equal(sent.token, 'token-second');
  assert.equal(sent.body.threadId, 'thread-second');
  const raw = Buffer.from(sent.body.raw, 'base64url').toString('utf8');
  assert.match(raw, /From: second@example\.com/);
  assert.match(raw, /To: sender-second@example\.com/);

  const disconnect = await post('/api/v1/integrations/gmail/disconnect', { headers: { ...stateHeader, 'content-type': 'application/json' }, body: JSON.stringify({ account: accounts.first }) });
  assert.equal(disconnect.status, 200);
  const remaining = cookie(disconnect, 'social_inbox_gmail');
  assert.ok(remaining);
  const remainingChannel = (await (await get('/api/v1/channels', { headers: { ...auth, cookie: pair(remaining) } })).json()).find((row) => row.id === 'ch_email');
  assert.deepEqual(remainingChannel.gmailAccounts.connected, [accounts.second]);

  console.log('PASS: two Gmail accounts can connect simultaneously; account hints and allowlist; cookies merge; scoped import IDs; replies use the correct account/token; disconnect preserves the other account. All requests mocked.');
})().catch((error) => { console.error(error); process.exitCode = 1; });
