"use client";
// App-wide state: logged-in user, toasts, real-time events, menu counters, theme.

import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { api, clearToken, Counters, eventsUrl, getToken, setToken, User } from "@/lib/api";
import { keycloakLogoutUrl } from "@/lib/oidc";
import { CHANNEL } from "@/lib/format";

type Toast = { id: number; text: string; kind: "" | "ok" | "err" };
type Theme = "light" | "dark";

interface AppState {
  user: User | null;
  ready: boolean;
  login: (email: string, password: string) => Promise<void>;
  /** After the Keycloak (OAuth2 + PKCE) redirect: keep the access token, load the user. */
  loginWithToken: (token: string) => Promise<void>;
  logout: () => void;
  toast: (text: string, kind?: Toast["kind"]) => void;
  counters: Counters;
  refreshCounters: () => Promise<void>;
  live: boolean;
  /** Increments on every server event: pages reload their data when it changes. */
  version: number;
  lastEvent: { event: string; data: Record<string, string> } | null;
  theme: Theme;
  toggleTheme: () => void;
}

const Ctx = createContext<AppState | null>(null);

export function useApp(): AppState {
  const ctx = useContext(Ctx);
  if (!ctx) throw new Error("useApp outside <AppProvider>");
  return ctx;
}

export function AppProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [ready, setReady] = useState(false);
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [counters, setCounters] = useState<Counters>({ inbox: 0, toValidate: 0, spam: 0, channelsOnline: 0 });
  const [live, setLive] = useState(false);
  const [version, setVersion] = useState(0);
  const [lastEvent, setLastEvent] = useState<AppState["lastEvent"]>(null);
  const [theme, setTheme] = useState<Theme>("light");
  const nextId = useRef(1);

  const toast = useCallback((text: string, kind: Toast["kind"] = "") => {
    const id = nextId.current++;
    setToasts((t) => [...t, { id, text, kind }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 4500);
  }, []);

  const refreshCounters = useCallback(async () => {
    try {
      setCounters(await api.counters());
    } catch {
      /* counters are not critical */
    }
  }, []);

  // Restore the session and the theme
  useEffect(() => {
    const saved = (localStorage.getItem("social_inbox_theme") as Theme) || "light";
    setTheme(saved);
    document.documentElement.dataset.theme = saved;
    if (!getToken()) {
      setReady(true);
      return;
    }
    api.me().then(setUser).catch(() => clearToken()).finally(() => setReady(true));
  }, []);

  // Real-time stream once logged in; hosted polling, with a 5 s gateway fallback
  useEffect(() => {
    if (!user) return;
    refreshCounters();
    const token = getToken();
    if (!token) return;
    const hosted = process.env.NEXT_PUBLIC_SOCIAL_INBOX_SERVER === "true";
    let poll: ReturnType<typeof setInterval> | null = hosted
      ? setInterval(() => { setVersion((v) => v + 1); refreshCounters(); }, 15000)
      : null;
    const es = new EventSource(eventsUrl(token));
    const bump = (event: string) => (e: MessageEvent) => {
      const data = JSON.parse(e.data);
      setLastEvent({ event, data });
      setVersion((v) => v + 1);
      refreshCounters();
      if (event === "message.new") {
        toast(`Nouveau message ${CHANNEL[data.channel as keyof typeof CHANNEL] ?? ""} de ${data.contactName}`);
      }
    };
    es.onopen = () => setLive(true);
    es.addEventListener("message.new", bump("message.new"));
    es.addEventListener("message.analyzed", bump("message.analyzed"));
    es.addEventListener("message.sent", bump("message.sent"));
    es.addEventListener("attachment.updated", bump("attachment.updated"));
    es.onerror = () => {
      es.close();
      setLive(false);
      if (!poll) poll = setInterval(() => { setVersion((v) => v + 1); refreshCounters(); }, 5000);
    };
    return () => {
      es.close();
      if (poll) clearInterval(poll);
    };
  }, [user, refreshCounters, toast]);

  const login = useCallback(async (email: string, password: string) => {
    const r = await api.login(email, password);
    setToken(r.accessToken);
    setUser(r.user);
  }, []);

  const loginWithToken = useCallback(async (token: string) => {
    setToken(token);
    setUser(await api.me());
  }, []);

  const logout = useCallback(async () => {
    clearToken();
    setUser(null);
    if (process.env.NEXT_PUBLIC_SOCIAL_INBOX_SERVER === "true") {
      await fetch('/api/v1/auth/logout', { method: 'POST' }).catch(() => {});
    }
    // Signed in with Keycloak: also close the Keycloak session (single sign-out)
    try {
      const cfg = (await api.authConfig()).keycloak;
      const url = cfg && keycloakLogoutUrl(cfg);
      if (url) {
        window.location.href = url;
        return;
      }
    } catch {
      /* gateway unreachable: local logout only */
    }
    window.location.href = "/login/";
  }, []);

  const toggleTheme = useCallback(() => {
    setTheme((t) => {
      const next = t === "light" ? "dark" : "light";
      localStorage.setItem("social_inbox_theme", next);
      document.documentElement.dataset.theme = next;
      return next;
    });
  }, []);

  return (
    <Ctx.Provider
      value={{ user, ready, login, loginWithToken, logout, toast, counters, refreshCounters, live, version, lastEvent, theme, toggleTheme }}
    >
      {children}
      <div id="toasts" aria-live="polite">
        {toasts.map((t) => (
          <div key={t.id} className={`toast ${t.kind}`}>{t.text}</div>
        ))}
      </div>
    </Ctx.Provider>
  );
}
