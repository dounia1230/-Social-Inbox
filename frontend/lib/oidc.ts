// OAuth2 Authorization Code flow with PKCE, against Keycloak (OpenID Connect).
//
// 1. startLogin: create a random code_verifier, send its SHA-256 (code_challenge)
//    to Keycloak and redirect the browser to the Keycloak login page.
// 2. Keycloak authenticates the user and redirects back to /login/?code=...&state=...
// 3. finishLogin: exchange the code + the original code_verifier for tokens.
//    Without the verifier, a stolen code is useless: that's what PKCE protects.
// The app never sees the user's password; the gateway checks the JWT signature.

export interface KeycloakConfig { url: string; realm: string; clientId: string }

const PKCE_KEY = "social_inbox_pkce";
const ID_TOKEN_KEY = "social_inbox_id_token";

const endpoint = (c: KeycloakConfig, path: string) =>
  `${c.url.replace(/\/$/, "")}/realms/${c.realm}/protocol/openid-connect/${path}`;
const redirectUri = () => `${window.location.origin}/login/`;

function base64url(bytes: ArrayBuffer | Uint8Array): string {
  const arr = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  let s = "";
  arr.forEach((b) => (s += String.fromCharCode(b)));
  return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

const random = (n: number) => base64url(crypto.getRandomValues(new Uint8Array(n)));

export async function startLogin(c: KeycloakConfig): Promise<void> {
  const verifier = random(48);
  const state = random(16);
  const challenge = base64url(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier)));
  sessionStorage.setItem(PKCE_KEY, JSON.stringify({ verifier, state }));
  const params = new URLSearchParams({
    client_id: c.clientId,
    response_type: "code",
    scope: "openid profile email",
    redirect_uri: redirectUri(),
    code_challenge: challenge,
    code_challenge_method: "S256",
    state,
  });
  window.location.href = `${endpoint(c, "auth")}?${params}`;
}

export async function finishLogin(c: KeycloakConfig, code: string, state: string): Promise<string> {
  const saved = JSON.parse(sessionStorage.getItem(PKCE_KEY) ?? "{}");
  sessionStorage.removeItem(PKCE_KEY);
  if (!saved.verifier || saved.state !== state) throw new Error("state"); // CSRF protection
  const res = await fetch(endpoint(c, "token"), {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({
      grant_type: "authorization_code",
      client_id: c.clientId,
      code,
      redirect_uri: redirectUri(),
      code_verifier: saved.verifier,
    }),
  });
  if (!res.ok) throw new Error("token");
  const tokens = await res.json();
  if (tokens.id_token) localStorage.setItem(ID_TOKEN_KEY, tokens.id_token);
  return tokens.access_token as string;
}

/** Ends the Keycloak session too (single sign-out), then comes back to /login/. */
export function keycloakLogoutUrl(c: KeycloakConfig): string | null {
  const idToken = localStorage.getItem(ID_TOKEN_KEY);
  if (!idToken) return null;
  localStorage.removeItem(ID_TOKEN_KEY);
  const params = new URLSearchParams({
    client_id: c.clientId,
    id_token_hint: idToken,
    post_logout_redirect_uri: redirectUri(),
  });
  return `${endpoint(c, "logout")}?${params}`;
}
