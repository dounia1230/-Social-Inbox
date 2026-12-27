const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const Module = require('node:module');
const ts = require('typescript');
const { NextRequest } = require('next/server');

const filename = path.resolve(__dirname, '../server/api.ts');
const compiled = ts.transpileModule(fs.readFileSync(filename, 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
const app = new Module(filename, module);
app.filename = filename;
app.paths = Module._nodeModulePaths(path.dirname(filename));
app._compile(compiled, filename);
const { GET, POST } = app.exports;

process.env.APP_ADMIN_PASSWORD = 'synthetic-draft-password';
process.env.GOOGLE_CLIENT_SECRET = 'synthetic-draft-secret';
process.env.VERCEL = '1';
global.fetch = async () => { throw new Error('Unexpected external request in draft test'); };

const req = (route, options = {}) => new NextRequest('https://social-inbox.example.test' + route, options);
const post = (route, options = {}) => POST(req(route, { method: 'POST', ...options }));
const get = (route, options = {}) => GET(req(route, options));
const headers = (token, cookie) => ({ Authorization: `Bearer ${token}`, ...(cookie ? { cookie } : {}), 'content-type': 'application/json' });
const cookiePair = (response) => { const c = response.cookies.get('social_inbox_vercel_demo'); assert.ok(c); return `${c.name}=${c.value}`; };

(async () => {
  const login = await post('/api/v1/auth/login', { headers: { 'content-type': 'application/json' }, body: JSON.stringify({ email: 'admin@social-inbox.local', password: process.env.APP_ADMIN_PASSWORD }) });
  assert.equal(login.status, 200);
  const token = (await login.json()).accessToken;
  async function simulate(text, name = 'Client', subject = '') {
    const response = await post('/api/v1/dev/fake-message', { headers: headers(token), body: JSON.stringify({ channel: 'email', contactName: name, handle: 'sender@example.com', subject, text }) });
    assert.equal(response.status, 200);
    const id = (await response.json()).id;
    const cookie = cookiePair(response);
    const detail = await get(`/api/v1/messages/${id}`, { headers: headers(token, cookie) });
    assert.equal(detail.status, 200);
    return { id, cookie, detail: await detail.json() };
  }

  const application = await simulate('Dear Hiring Team at Yassir, I am writing to express my interest in the Analytics Manager position at Yassir. I am excited about ride-hailing, delivery, and fintech verticals. Sincerely, Adam Aghzaf adam@example.invalid +212 600 000 000', 'BOgy', 'Application for Analytics Manager');
  assert.equal(application.detail.language, 'en');
  assert.equal(application.detail.contact.name, 'Adam Aghzaf');
  assert.equal(application.detail.analysis.category.id, 'question');
  assert.match(application.detail.draft.text, /Dear Adam,/);
  assert.match(application.detail.draft.text, /Analytics Manager position at Yassir/);
  assert.match(application.detail.draft.text, /received your application/);
  assert.match(application.detail.draft.text, /recruitment team/);
  assert.doesNotMatch(application.detail.draft.text, /Bonjour|commande|BOgy|https:\/\/|token=/i);

  const regenerated = await post(`/api/v1/messages/${application.id}/draft/regenerate`, { headers: headers(token, application.cookie), body: '{}' });
  assert.equal(regenerated.status, 200);
  const regeneratedDraft = await regenerated.json();
  assert.equal(regeneratedDraft.version, 2);
  assert.match(regeneratedDraft.text, /Dear Adam,/);
  assert.match(regeneratedDraft.text, /Analytics Manager/);

  const order = await simulate('Bonjour, où en est ma commande #12345 ? Merci.', 'Marie Dupont', 'Suivi de commande');
  assert.equal(order.detail.language, 'fr');
  assert.equal(order.detail.analysis.category.id, 'commande');
  assert.match(order.detail.draft.text, /Bonjour Marie,/);
  assert.match(order.detail.draft.text, /commande/);
  assert.doesNotMatch(order.detail.draft.text, /Hello|Dear/);

  const support = await simulate('Dear team, I am writing because I cannot sign in to my account. Could you help me? Regards,\nAlex Martin', 'BOgy');
  assert.equal(support.detail.language, 'en');
  assert.match(support.detail.draft.text, /Hello Alex,/);
  assert.doesNotMatch(support.detail.draft.text, /Bonjour|commande|BOgy/);

  const frenchApplication = await simulate('Bonjour, je souhaite postuler au poste de responsable analytique chez Yassir. Merci.\nCordialement,\nSamira Benali', 'Client');
  assert.equal(frenchApplication.detail.language, 'fr');
  assert.equal(frenchApplication.detail.analysis.category.id, 'question');
  assert.match(frenchApplication.detail.draft.text, /Bonjour Samira,/);
  assert.match(frenchApplication.detail.draft.text, /candidature/);
  assert.match(frenchApplication.detail.draft.text, /recrutement/);
  assert.doesNotMatch(frenchApplication.detail.draft.text, /commande/i);

  const contactData = await simulate('Hello, I am applying for a position. Kind regards,\nAlex Martin | alex@example.com | +212 600 000 000', 'Client');
  assert.equal(contactData.detail.language, 'en');
  assert.equal(contactData.detail.contact.name, 'Alex Martin');
  assert.match(contactData.detail.draft.text, /Dear Alex,/);
  assert.doesNotMatch(contactData.detail.draft.text, /example\.com|212|000/);

  const noName = await simulate('Dear team, this is my application for an opportunity. Regards,\nhttps://example.invalid/approve?token=synthetic', 'BOgy');
  assert.equal(noName.detail.language, 'en');
  assert.doesNotMatch(noName.detail.draft.text, /BOgy|token|https/);

  const englishOrder = await simulate('Hello, could you please check my order #12345? Thank you.', 'Marie Dupont', 'Order status');
  assert.equal(englishOrder.detail.language, 'en');
  assert.equal(englishOrder.detail.analysis.category.id, 'commande');
  assert.match(englishOrder.detail.draft.text, /Hello Marie,/);
  assert.match(englishOrder.detail.draft.text, /your order/);
  assert.doesNotMatch(englishOrder.detail.draft.text, /Bonjour|commande|refund/i);

  const frenchSupport = await simulate('Bonjour, l’application ne fonctionne pas et affiche une erreur. Merci.', 'Client');
  assert.equal(frenchSupport.detail.language, 'fr');
  assert.equal(frenchSupport.detail.analysis.category.id, 'support');
  assert.doesNotMatch(frenchSupport.detail.draft.text, /candidature|recrutement/i);

  console.log('PASS: English/French language detection; professional recruitment replies; role/company and signature extraction; no order misclassification; safe link handling; regeneration; French order and support preservation. No external requests.');
})().catch((error) => { console.error(error); process.exitCode = 1; });
