// Social Inbox – single API client for the Next.js frontend (Contrat d'API, correction n°4).
// Copy this file to frontend/lib/api.ts, then replace the mock data screen by screen,
// in the order of section 02: Inbox, Spam, Statistics, Channels & team, Risk.
//
// .env.local of the frontend:  NEXT_PUBLIC_API_URL=http://localhost:8000/api/v1

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000/api/v1";
const TOKEN_KEY = "social_inbox_token";

// ---------------------------------------------------------------- types (subset of the contract)
export type Channel = "email" | "whatsapp" | "telegram" | "facebook";
export type RiskLevel = "low" | "medium" | "high" | "critical";
export type Status =
  | "analyzing" | "draft_ready" | "to_validate" | "approved" | "sent" | "rejected" | "spam" | "failed";
export type Role = "admin" | "agent";
export type SpamVerdict = "clean" | "suspect" | "spam" | "phishing" | "newsletter";

export interface User { id: string; name: string; email: string; role: Role }
export interface Page<T> { items: T[]; total: number }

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

export interface Draft { id: string; version: number; text: string; sources: string[]; commitments: string[] }

export interface MessageDetail {
  id: string;
  channel: Channel;
  contact: { name: string; handle: string; orderRef: string | null };
  text: string;
  receivedAt: string;
  language: string;
  status: Status;
  attachments: unknown[];
  analysis: {
    state: "pending" | "done";
    spam: { verdict: SpamVerdict; score: number };
    category: { id: string; label: string; confidence: number };
    risk: { level: RiskLevel; score: number; reasons: string[]; alert: string | null };
    modelVersion: string;
  };
  draft: Draft | null;
  channelWindow: { open: boolean; hoursLeft: number | null };
  permissions: { canApprove: boolean };
}

// Display labels (section 01)
export const RISK_LABEL: Record<RiskLevel, string> = { low: "Faible", medium: "Moyen", high: "Élevé", critical: "Critique" };
export const STATUS_LABEL: Record<Status, string> = {
  analyzing: "Analyse en cours", draft_ready: "Brouillon prêt", to_validate: "À valider", approved: "Approuvé",
  sent: "Envoyé", rejected: "Rejeté", spam: "Spam", failed: "Échec d'envoi",
};
export const ROLE_LABEL: Record<Role, string> = { admin: "Admin", agent: "Agent" };

// ---------------------------------------------------------------- token + fetch
export const getToken = () => (typeof window === "undefined" ? null : localStorage.getItem(TOKEN_KEY));
export const setToken = (t: string) => localStorage.setItem(TOKEN_KEY, t);
export const clearToken = () => localStorage.removeItem(TOKEN_KEY);

export class ApiError extends Error {
  constructor(public status: number, public detail: string) {
    super(detail);
  }
}

async function request<T>(path: string, init: RequestInit = {}, query?: Record<string, unknown>): Promise<T> {
  const url = new URL(API_URL + path);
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
    if (typeof window !== "undefined") window.location.href = "/login"; // correction n°5
  }
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new ApiError(res.status, typeof body.detail === "string" ? body.detail : "error");
  }
  return res.json() as Promise<T>;
}

const get = <T>(path: string, query?: Record<string, unknown>) => request<T>(path, {}, query);
const send = <T>(method: string, path: string, body?: unknown) =>
  request<T>(path, { method, body: body === undefined ? undefined : JSON.stringify(body) });

// ---------------------------------------------------------------- routes
export const api = {
  // Login + menu
  async login(email: string, password: string) {
    const r = await send<{ accessToken: string; user: User }>("POST", "/auth/login", { email, password });
    setToken(r.accessToken);
    return r.user;
  },
  me: () => get<User>("/auth/me"),
  counters: () => get<{ inbox: number; toValidate: number; spam: number; channelsOnline: number }>("/counters"),

  // Inbox + validation
  messages: (q: { filter?: "to_validate" | "high_risk" | "critical"; category?: string; q?: string; page?: number; pageSize?: number } = {}) =>
    get<Page<MessageItem>>("/messages", q),
  message: (id: string) => get<MessageDetail>(`/messages/${id}`),
  editDraft: (draftId: string, text: string) => send<Draft>("PUT", `/drafts/${draftId}`, { text }),
  regenerate: (messageId: string, instruction = "") =>
    send<Draft>("POST", `/messages/${messageId}/draft/regenerate`, { instruction }),
  /** Throws ApiError(403, "forbidden_risk_level") if the role is not enough: show a message. */
  approve: (draftId: string) => send<{ status: Status; sentAt: string | null }>("POST", `/drafts/${draftId}/approve`),
  reject: (draftId: string, reason = "") => send<{ status: Status }>("POST", `/drafts/${draftId}/reject`, { reason }),
  reply: (messageId: string, text: string) => send<{ status: Status; sentAt: string | null }>("POST", `/messages/${messageId}/reply`, { text }),
  assign: (messageId: string, userId: string) => send("POST", `/messages/${messageId}/assign`, { userId }),
  escalate: (messageId: string) => send("POST", `/messages/${messageId}/escalate`),
  categories: () => get<{ id: string; label: string; count: number }[]>("/categories"),

  // Risk & policies
  riskPolicies: () => get<unknown[]>("/risk/policies"),
  riskRules: () => get<{ id: string; condition: string; forcedLevel: RiskLevel; active: boolean }[]>("/risk/rules"),
  addRiskRule: (rule: { kind: "keywords" | "amount_gt"; value: string; forcedLevel: RiskLevel }) => send("POST", "/risk/rules", rule),
  toggleRiskRule: (id: string, active: boolean) => send("PATCH", `/risk/rules/${id}`, { active }),
  riskStats: (days = 7) => get<{ distribution: Record<RiskLevel, number>; quality: Record<string, number> }>("/risk/stats", { days }),

  // Spam
  spamSummary: () => get<Record<string, unknown>>("/spam/summary"),
  spamMessages: (tab: "suspect" | "spam" | "quarantine" | "newsletter", page = 1) =>
    get<Page<{ id: string; sender: string; senderLabel: string; channel: Channel; verdict: SpamVerdict; score: number; reason: string }>>(
      "/spam/messages", { tab, page }),
  notSpam: (id: string) => send("POST", `/spam/messages/${id}/not-spam`),
  block: (id: string) => send("POST", `/spam/messages/${id}/block`),
  blocklist: () => get<{ id: number; value: string; type: string }[]>("/blocklist"),
  addBlock: (value: string, type: "domain" | "sender" = "domain") => send("POST", "/blocklist", { value, type }),
  removeBlock: (id: number) => send("DELETE", `/blocklist/${id}`),
  allowlistCount: () => get<{ count: number }>("/allowlist/count"),
  spamSettings: () => get<Record<string, boolean>>("/spam/settings"),
  saveSpamSettings: (s: Record<string, boolean>) => send("PUT", "/spam/settings", s),

  // Statistics, channels, team
  stats: (days = 7) => get<Record<string, unknown>>("/stats", { days }),
  channels: () => get<{ id: string; type: Channel; provider: string; status: "connected" | "action_required" | "disconnected"; account: string; lastMessageAt: string | null; details: string[] }[]>("/channels"),
  testChannel: (id: string) => send<{ ok: boolean; latencyMs: number }>("POST", `/channels/${id}/test`),
  team: () => get<{ id: string; name: string; role: Role; canValidate: string }[]>("/team"),
  invite: (m: { name: string; email: string; role: Role }) => send("POST", "/team/invite", m),
  validationRules: () => get<unknown[]>("/validation-rules"),
};

// ---------------------------------------------------------------- real time (section 05)
type Handlers = {
  onNew?: (e: { id: string; channel: Channel; contactName: string }) => void;
  onAnalyzed?: (e: { id: string; riskLevel: RiskLevel; status: Status }) => void;
  onSent?: (e: { id: string }) => void;
};

/** Server-Sent Events; the token goes in the URL because EventSource can't send headers.
 *  Returns a function that closes the stream. Falls back to polling every 5 s on error. */
export function subscribeEvents(h: Handlers, onPoll?: () => void): () => void {
  const token = getToken();
  if (!token) return () => {};
  const es = new EventSource(`${API_URL}/events?token=${encodeURIComponent(token)}`);
  let poll: ReturnType<typeof setInterval> | null = null;
  es.addEventListener("message.new", (e) => h.onNew?.(JSON.parse((e as MessageEvent).data)));
  es.addEventListener("message.analyzed", (e) => h.onAnalyzed?.(JSON.parse((e as MessageEvent).data)));
  es.addEventListener("message.sent", (e) => h.onSent?.(JSON.parse((e as MessageEvent).data)));
  es.onerror = () => {
    if (!poll && onPoll) poll = setInterval(onPoll, 5000);
  };
  return () => {
    es.close();
    if (poll) clearInterval(poll);
  };
}
