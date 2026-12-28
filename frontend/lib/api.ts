// Social Inbox – single API client (Contrat d'API, correction n°4).
// Every screen goes through this file: one place for the base URL, the token,
// the 401 redirect and the error messages.

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "/api/v1";
const TOKEN_KEY = "social_inbox_token";

// ---------------------------------------------------------------- types (contract)
export type Channel = "email" | "whatsapp" | "telegram" | "facebook";
export type RiskLevel = "low" | "medium" | "high" | "critical";
export type Status =
  | "analyzing" | "draft_ready" | "to_validate" | "approved" | "sent" | "rejected" | "spam" | "failed";
export type Role = "admin" | "agent";
export type SpamVerdict = "clean" | "suspect" | "spam" | "phishing" | "newsletter";

export interface User { id: string; name: string; email: string; role: Role }
export interface Page<T> { items: T[]; total: number }
export interface Counters { inbox: number; toValidate: number; spam: number; channelsOnline: number }

export interface MessageItem {
  id: string;
  contact: { name: string };
  channel: Channel;
  preview: string;
  receivedAt: string;
  category: { id: string; label: string };
  risk: { level: RiskLevel; score: number };
  status: Status;
  attachmentsCount: number;
  confidence: number;
}

export interface Draft {
  id: string; version: number; text: string; sources: string[]; commitments: string[]; status?: string;
}

export type CandidateDecision = "confirmed" | "dismissed";

export interface PdfAttachment {
  id: string;
  filename: string;
  size: number;
  status: "pending" | "ready" | "blocked" | "too_large" | "invalid" | "unreadable" | "unavailable";
  candidateStatus: "none" | "suggested" | CandidateDecision;
}

export interface Candidate extends PdfAttachment {
  messageId: string;
  contactName: string;
  subject: string;
  receivedAt: string;
}

export interface MessageDetail {
  id: string;
  channel: Channel;
  contact: { name: string; handle: string; orderRef: string | null };
  subject: string;
  text: string;
  receivedAt: string;
  language: string;
  status: Status;
  assignedTo: string | null;
  attachments: PdfAttachment[];
  attachmentsUnavailable?: boolean;
  analysis: {
    state: "pending" | "done";
    spam: { verdict: SpamVerdict; score: number };
    category: { id: string; label: string; confidence: number };
    risk: { level: RiskLevel; score: number; reasons: string[]; alert: string | null };
    modelVersion: string;
  };
  draft: Draft | null;
  channelWindow: { open: boolean; hoursLeft: number | null };
  permissions: { canApprove: boolean; pdfDraftRestricted?: boolean };
}

export interface ConversationEntry {
  id: string; direction: "in" | "out"; text: string; at: string | null; status: string;
  riskLevel?: RiskLevel; current?: boolean;
}

export interface SpamSummary {
  blockedToday: number; filteredBeforeAiRate: number; suspectsToReview: number;
  falsePositiveRate30d: number; quarantined: number;
  tabCounts: Record<SpamTab, number>;
}
export type SpamTab = "suspect" | "spam" | "quarantine" | "newsletter";
export interface SpamItem {
  id: string; sender: string; senderLabel: string; channel: Channel; verdict: SpamVerdict;
  score: number; reason: string; preview: string;
}
export interface SpamSettings {
  deleteAfter30Days: boolean; neverReplyNoreply: boolean; blockExecutables: boolean; alertOnBurst: boolean;
}

export interface Stats {
  firstResponseMinutes: { current: number | null; previous: number | null };
  drafts: { acceptedRate: number; modifiedRate: number; rejectedRate: number };
  processed: { total: number; spamToday: number };
  slaRespected: { overall: number | null; critical: number | null };
  byChannel: { channel: Channel; rate: number }[];
  byDay: { date: string; count: number }[];
  byRisk: Record<RiskLevel, number>;
  classificationQuality: { category: string; precision: number; corrections: number; advice: string | null }[];
  responseTimeByRisk: { level: RiskLevel; avgMinutes: number | null; inTargetRate: number | null }[];
  suggestion: string | null;
}

export interface RiskPolicy {
  level: RiskLevel; examples: string; validator: Role; autoSend: boolean; targetMinutes: number; alerts: string[];
}
export interface RiskRule { id: string; condition: string; forcedLevel: RiskLevel; active: boolean }
export interface RiskStats {
  distribution: Record<RiskLevel, number>;
  quality: { missedRiskRate: number; humanCorrectedRate: number; lowCheckedPerWeek: number };
}
export interface ChannelInfo {
  id: string; type: Channel; provider: string;
  status: "connected" | "action_required" | "disconnected" | "demo";
  account: string; lastMessageAt: string | null; details: string[];
  gmailAccounts?: { configured: string[]; connected: string[] };
}
export interface ChannelTest { ok: boolean; latencyMs: number; account?: string | null }
export interface Member { id: string; name: string; email: string; role: Role; canValidate: string }

// ---------------------------------------------------------------- token
export const getToken = () => (typeof window === "undefined" ? null : localStorage.getItem(TOKEN_KEY));
export const setToken = (t: string) => localStorage.setItem(TOKEN_KEY, t);
export const clearToken = () => localStorage.removeItem(TOKEN_KEY);

export class ApiError extends Error {
  constructor(public status: number, public detail: string) {
    super(detail);
  }
}

export const ERRORS: Record<string, string> = {
  forbidden_risk_level: "Niveau de risque trop élevé pour votre rôle : seul un administrateur peut valider.",
  invalid_state: "Action impossible dans l'état actuel du message.",
  not_found: "Élément introuvable.",
  forbidden: "Action réservée aux administrateurs.",
  gmail_not_configured: "Placez le fichier OAuth dans secrets/gmail_credentials.json avant de connecter Gmail.",
  gmail_desktop_credentials_required: "Le fichier OAuth doit correspondre à un client Google de type Application de bureau.",
  gmail_local_origin_required: "Ouvrez Social Inbox sur localhost ou 127.0.0.1 pour autoriser Gmail.",
  gmail_oauth_expired: "La session d’autorisation a expiré. Cliquez de nouveau sur Connecter Gmail.",
  gmail_oauth_denied: "Autorisation Google refusée ou annulée. Vérifiez les utilisateurs de test dans Google Cloud.",
  gmail_refresh_required: "Google n’a pas fourni de jeton renouvelable. Relancez la connexion et acceptez l’autorisation.",
  gmail_scope: "Google n’a pas accordé l’autorisation Gmail demandée.",
  gmail_oauth_failed: "Google n’a pas confirmé la connexion Gmail. Relancez-la depuis Social Inbox.",
  gmail_account_mismatch: "Sélectionnez la boîte Gmail déjà associée à Social Inbox.",
  gmail_mailbox_unknown: "Impossible de vérifier l’identité du compte Gmail déjà associé à Social Inbox.",
  forbidden_pdf_draft: "Les brouillons basés sur des PDF sont réservés aux administrateurs.",
  pdf_scan_pending: "Le contrôle du PDF est en cours. Réessayez quand la pièce jointe est disponible.",
  pdf_text_unavailable: "Aucun PDF contrôlé ne contient de texte exploitable.",
  pdf_answer_not_grounded: "Les passages du PDF ne permettent pas de rédiger une réponse avec une source vérifiable.",
  pdf_drafting_unavailable: "La rédaction basée sur les PDF est temporairement indisponible.",
  invalid_credentials: "Email ou mot de passe incorrect.",
  too_many_requests: "Trop de tentatives, réessayez dans une minute.",
  service_unavailable: "Un service ne répond pas, réessayez dans un instant.",
};

export function errorMessage(err: unknown): string {
  if (err instanceof ApiError) return ERRORS[err.detail] ?? `Erreur : ${err.detail}`;
  return "Erreur réseau : le serveur est-il lancé ?";
}

// ---------------------------------------------------------------- fetch
async function requestResponse(path: string, init: RequestInit = {}, query?: Record<string, unknown>): Promise<Response> {
  const base = API_URL.startsWith("http") ? API_URL : window.location.origin + API_URL;
  const url = new URL(base + path);
  Object.entries(query ?? {}).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== "") url.searchParams.set(k, String(v));
  });
  const token = getToken();
  const res = await fetch(url, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...init.headers,
    },
  });
  if (res.status === 401 && path !== "/auth/login") {
    clearToken();
    window.location.href = "/login/"; // correction n°5: expired session -> login
  }
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new ApiError(res.status, typeof body.detail === "string" ? body.detail : "error");
  }
  return res;
}

async function request<T>(path: string, init: RequestInit = {}, query?: Record<string, unknown>): Promise<T> {
  return (await requestResponse(path, init, query)).json().catch(() => ({})) as Promise<T>;
}

const get = <T>(path: string, query?: Record<string, unknown>) => request<T>(path, {}, query);
const send = <T>(method: string, path: string, body?: unknown) =>
  request<T>(path, { method, body: body === undefined ? undefined : JSON.stringify(body) });

export async function downloadPdf(attachment: PdfAttachment) {
  const res = await requestResponse(`/attachments/${attachment.id}/download`);
  const url = URL.createObjectURL(await res.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = attachment.filename;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// ---------------------------------------------------------------- routes
export const api = {
  login: (email: string, password: string) =>
    send<{ accessToken: string; user: User }>("POST", "/auth/login", { email, password }),
  me: () => get<User>("/auth/me"),
  authConfig: () => get<{ keycloak: { url: string; realm: string; clientId: string } | null; secureAdmin?: boolean }>("/auth/config"),
  counters: () => get<Counters>("/counters"),
  startLocalGmail: (origin: string) => send<{ url: string }>("POST", "/integrations/gmail/start", { origin }),
  completeLocalGmail: (result: { state: string; code?: string; error?: string }) =>
    send<{ account: string }>("POST", "/integrations/gmail/complete", result),

  // Inbox + validation
  messages: (q: { filter?: string; category?: string; q?: string; page?: number; pageSize?: number } = {}) =>
    get<Page<MessageItem>>("/messages", q),
  message: (id: string) => get<MessageDetail>(`/messages/${id}`),
  candidates: () => get<Candidate[]>("/candidates"),
  reviewCandidate: (id: string, status: CandidateDecision) =>
    send<PdfAttachment>("PUT", `/attachments/${id}/candidate`, { status }),
  conversation: (id: string) => get<ConversationEntry[]>(`/messages/${id}/conversation`),
  editDraft: (draftId: string, text: string) => send<Draft>("PUT", `/drafts/${draftId}`, { text }),
  regenerate: (messageId: string, instruction = "", usePdfs = false) =>
    send<Draft>("POST", `/messages/${messageId}/draft/regenerate`, { instruction, usePdfs }),
  approve: (draftId: string) => send<{ status: Status; sentAt: string | null }>("POST", `/drafts/${draftId}/approve`),
  reject: (draftId: string, reason = "") => send<{ status: Status }>("POST", `/drafts/${draftId}/reject`, { reason }),
  reply: (messageId: string, text: string) =>
    send<{ status: Status; sentAt: string | null }>("POST", `/messages/${messageId}/reply`, { text }),
  escalate: (messageId: string) => send("POST", `/messages/${messageId}/escalate`),
  categories: () => get<{ id: string; label: string; count: number }[]>("/categories"),
  toReclassify: (maxConfidence = 0.8) => get<Page<MessageItem>>("/reclassify", { maxConfidence }),
  changeCategory: (messageId: string, category: string) =>
    send<MessageItem>("POST", `/messages/${messageId}/category`, { category }),
  fakeMessage: (m: { channel: string; contactName: string; handle: string; text: string }) =>
    send<{ id: string }>("POST", "/dev/fake-message", m),

  // Risk
  riskPolicies: () => get<RiskPolicy[]>("/risk/policies"),
  riskRules: () => get<RiskRule[]>("/risk/rules"),
  addRiskRule: (rule: { kind: "keywords" | "amount_gt"; value: string; forcedLevel: RiskLevel }) =>
    send<RiskRule>("POST", "/risk/rules", rule),
  toggleRiskRule: (id: string, active: boolean) => send<RiskRule>("PATCH", `/risk/rules/${id}`, { active }),
  riskStats: (days = 7) => get<RiskStats>("/risk/stats", { days }),

  // Spam
  spamSummary: () => get<SpamSummary>("/spam/summary"),
  spamMessages: (tab: SpamTab) => get<Page<SpamItem>>("/spam/messages", { tab }),
  notSpam: (id: string) => send("POST", `/spam/messages/${id}/not-spam`),
  block: (id: string) => send<{ value: string }>("POST", `/spam/messages/${id}/block`),
  blocklist: () => get<{ id: number; value: string; type: string }[]>("/blocklist"),
  addBlock: (value: string) =>
    send("POST", "/blocklist", { value, type: value.startsWith("@") ? "sender" : "domain" }),
  removeBlock: (id: number) => send("DELETE", `/blocklist/${id}`),
  allowlistCount: () => get<{ count: number }>("/allowlist/count"),
  spamSettings: () => get<SpamSettings>("/spam/settings"),
  saveSpamSettings: (s: SpamSettings) => send<SpamSettings>("PUT", "/spam/settings", s),

  // Statistics, channels, team
  stats: (days = 7) => get<Stats>("/stats", { days }),
  channels: () => get<ChannelInfo[]>("/channels"),
  testChannel: (id: string) => send<ChannelTest>("POST", `/channels/${id}/test`),
  team: () => get<Member[]>("/team"),
  invite: (m: { name: string; email: string; role: Role }) =>
    send<Member & { temporaryPassword: string }>("POST", "/team/invite", m),
};

/** EventSource cannot send headers: the hosted API uses its session cookie; the gateway uses a query token. */
export const eventsUrl = (token: string) => {
  const base = API_URL.startsWith("http") ? API_URL : window.location.origin + API_URL;
  return process.env.NEXT_PUBLIC_SOCIAL_INBOX_SERVER === "true"
    ? `${base}/events`
    : `${base}/events?token=${encodeURIComponent(token)}`;
};
