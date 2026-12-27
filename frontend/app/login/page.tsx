"use client";
// Keycloak OAuth2 + PKCE, local demo login, and a secure hosted administrator password.

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { useApp } from "@/components/providers";
import { Brand } from "@/components/Shell";
import { Spinner } from "@/components/ui";
import { api, errorMessage } from "@/lib/api";
import { finishLogin, KeycloakConfig, startLogin } from "@/lib/oidc";

export default function LoginPage() {
  const { login, loginWithToken, user, ready } = useApp();
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [kc, setKc] = useState<KeycloakConfig | null>(null);
  const [secureAdmin, setSecureAdmin] = useState<boolean | null>(null);
  const [returning, setReturning] = useState(false);

  useEffect(() => {
    if (ready && user && !returning) router.replace("/inbox/");
  }, [ready, user, router, returning]);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const code = params.get("code");
    const state = params.get("state");
    api.authConfig().then(async (config) => {
      const keycloak = config.keycloak;
      setKc(keycloak);
      setSecureAdmin(!!config.secureAdmin);
      if (keycloak && code && state) {
        setReturning(true);
        try {
          await loginWithToken(await finishLogin(keycloak, code, state));
          router.replace("/inbox/");
        } catch {
          setError("Connexion Keycloak impossible : réessayez.");
          window.history.replaceState(null, "", "/login/");
          setReturning(false);
        }
      }
    }).catch(() => setSecureAdmin(false));
  }, [loginWithToken, router]);

  async function submit(mail = email, pass = password) {
    setBusy(true);
    setError("");
    try {
      await login(mail, pass);
      router.replace("/inbox/");
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="login">
      <aside className="login-brand">
        <Brand />
        <div className="login-intro">
          <p>Vos conversations clients <strong>au même endroit.</strong></p>
          <ul>
            <li>Messages triés par risque et priorité</li>
            <li>Brouillons rédigés par une IA locale</li>
            <li>Validation humaine avant chaque envoi</li>
          </ul>
        </div>
      </aside>
      <main className="login-main">
        <div className="login-card">
          <div className="login-mobile-brand"><Brand /></div>
          <h1>Connexion</h1>
          <p className="muted">Accédez à la boîte de validation de votre équipe.</p>
          {returning ? <p role="status"><Spinner /> Connexion via Keycloak…</p> : (
            <>
              <form onSubmit={(e) => { e.preventDefault(); void submit(); }}>
                <label className="field" htmlFor="login-email">Adresse e-mail</label>
                <input id="login-email" type="email" required autoComplete="username" value={email}
                  onChange={(e) => setEmail(e.target.value)} />
                <label className="field" htmlFor="login-password">Mot de passe</label>
                <div className="password-field">
                  <input id="login-password" type={showPassword ? "text" : "password"} required
                    autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />
                  <button type="button" className="btn sm" onClick={() => setShowPassword(!showPassword)}>
                    {showPassword ? "Masquer" : "Afficher"}
                  </button>
                </div>
                {error && <p className="error" role="alert">{error}</p>}
                <button className="btn primary" type="submit" disabled={busy}>
                  {busy ? "Connexion…" : "Se connecter"}
                </button>
              </form>
              {kc && (
                <button className="btn login-sso" id="keycloak" onClick={() => startLogin(kc)}>
                  Se connecter avec Keycloak
                </button>
              )}
              {(process.env.NEXT_PUBLIC_SOCIAL_INBOX_SERVER !== "true" || secureAdmin === false) && (
                <div className="demo-accounts">
                  <span>Comptes de démonstration</span>
                  <div className="row">
                    {(["admin", "agent"] as const).map((who) => (
                      <button key={who} className="btn sm" data-demo={who} disabled={busy}
                        onClick={() => submit(`${who}@social-inbox.local`, `${who}123`)}>
                        {who === "admin" ? "Admin" : "Agent"}
                      </button>
                    ))}
                  </div>
                </div>
              )}
              {secureAdmin === true && <p className="muted small">Connexion administrateur sécurisée : utilisez le mot de passe configuré dans Vercel.</p>}
            </>
          )}
        </div>
      </main>
    </div>
  );
}
