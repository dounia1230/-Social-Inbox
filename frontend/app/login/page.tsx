"use client";
// Two ways in:
// - "Se connecter avec Keycloak": OAuth2 Authorization Code + PKCE (lib/oidc.ts),
//   shown when the gateway says Keycloak is enabled (GET /auth/config);
// - local email + password (JWT HS256), always available for the demo.

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { useApp } from "@/components/providers";
import { Logo } from "@/components/Shell";
import { Spinner } from "@/components/ui";
import { api, errorMessage } from "@/lib/api";
import { finishLogin, KeycloakConfig, startLogin } from "@/lib/oidc";

export default function LoginPage() {
  const { login, loginWithToken, user, ready } = useApp();
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [kc, setKc] = useState<KeycloakConfig | null>(null);
  const [returning, setReturning] = useState(false);

  useEffect(() => {
    if (ready && user && !returning) router.replace("/");
  }, [ready, user, router, returning]);

  // Keycloak config, and the redirect back from Keycloak (?code=...&state=...)
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const code = params.get("code");
    const state = params.get("state");
    api.authConfig().then(async ({ keycloak }) => {
      setKc(keycloak);
      if (keycloak && code && state) {
        setReturning(true);
        try {
          await loginWithToken(await finishLogin(keycloak, code, state));
          router.replace("/");
        } catch {
          setError("Connexion Keycloak impossible : réessayez.");
          window.history.replaceState(null, "", "/login/");
          setReturning(false);
        }
      }
    }).catch(() => {});
  }, [loginWithToken, router]);

  async function submit(mail = email, pass = password) {
    setBusy(true);
    setError("");
    try {
      await login(mail, pass);
      router.replace("/");
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  if (returning) {
    return <div className="login"><div className="card"><Spinner /> Connexion via Keycloak…</div></div>;
  }

  return (
    <div className="login">
      <div className="card">
        <div className="brand" style={{ color: "var(--text)", padding: "0 0 6px" }}>
          <div className="brand-mark"><Logo /></div> Social Inbox
        </div>
        <div className="muted">Boîte de réception unifiée, triée par IA, validée par un humain.</div>

        {kc && (
          <>
            <button className="btn primary" style={{ width: "100%", marginTop: 18 }} id="keycloak" onClick={() => startLogin(kc)}>
              Se connecter avec Keycloak
            </button>
            <div className="muted small" style={{ marginTop: 6 }}>OAuth2 · OpenID Connect · PKCE</div>
            <div className="muted small" style={{ textAlign: "center", margin: "14px 0 -6px" }}>ou avec un compte local</div>
          </>
        )}

        <form onSubmit={(e) => { e.preventDefault(); submit(); }}>
          <label className="field">Email
            <input type="email" required autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} />
          </label>
          <label className="field">Mot de passe
            <input type="password" required autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />
          </label>
          <div className="error">{error}</div>
          <button className={`btn ${kc ? "" : "primary"}`} type="submit" disabled={busy}>Se connecter</button>
        </form>
        <div className="demo-accounts">
          Comptes de démonstration :<br /><br />
          {(["admin", "agent"] as const).map((who) => (
            <button key={who} className="btn sm" data-demo={who} disabled={busy}
              onClick={() => { setEmail(`${who}@social-inbox.local`); setPassword(`${who}123`); submit(`${who}@social-inbox.local`, `${who}123`); }}>
              {who === "admin" ? "Admin" : "Agent"}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
