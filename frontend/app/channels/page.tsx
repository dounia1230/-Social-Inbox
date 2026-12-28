"use client";

import { useCallback, useEffect, useState } from "react";
import { useApp } from "@/components/providers";
import { Shell } from "@/components/Shell";
import { ChannelBadge, Loading, Spinner } from "@/components/ui";
import { api, ApiError, ChannelInfo, ChannelTest, errorMessage, getToken, Member, Role } from "@/lib/api";
import { ago, ROLE } from "@/lib/format";

const STATUS: Record<ChannelInfo["status"], [string, string]> = {
  connected: ["ok", "Connecté"], action_required: ["warn", "Action requise"], disconnected: ["bad", "Déconnecté"],
  demo: ["warn", "Mode démo"],
};

export default function ChannelsPage() {
  const { user, version, toast } = useApp();
  const [channels, setChannels] = useState<ChannelInfo[] | null>(null);
  const [team, setTeam] = useState<Member[]>([]);
  const [tests, setTests] = useState<Record<string, ChannelTest | "pending">>({});
  const [invite, setInvite] = useState<{ name: string; email: string; role: Role }>({ name: "", email: "", role: "agent" });
  const [invited, setInvited] = useState<string | null>(null);
  const [connectingGmail, setConnectingGmail] = useState(false);
  const isAdmin = user?.role === "admin";
  const hosted = process.env.NEXT_PUBLIC_SOCIAL_INBOX_SERVER === "true";

  const load = useCallback(async () => {
    const [c, t] = await Promise.all([api.channels(), api.team()]);
    setChannels(c); setTeam(t);
  }, []);
  useEffect(() => { if (user) load().catch((e) => toast(errorMessage(e), "err")); }, [user, load, version, toast]);

  useEffect(() => {
    if (!isAdmin || hosted) return;
    const url = new URL(window.location.href);
    const status = url.searchParams.get("gmail");
    if (status === "connected") toast("Gmail est connecté. Les nouveaux messages seront synchronisés.", "ok");
    if (status === "error") {
      toast(errorMessage(new ApiError(400, url.searchParams.get("reason") || "gmail_oauth_failed")), "err");
    }
    if (status) {
      url.searchParams.delete("gmail");
      url.searchParams.delete("reason");
      window.history.replaceState(window.history.state, "", url);
    }
  }, [hosted, isAdmin, toast]);

  async function connectLocalGmail() {
    setConnectingGmail(true);
    try {
      const { url } = await api.startLocalGmail(window.location.origin);
      window.location.assign(url);
    } catch (e) {
      toast(errorMessage(e), "err");
      setConnectingGmail(false);
    }
  }

  async function test(id: string) {
    setTests((t) => ({ ...t, [id]: "pending" }));
    try {
      const result = await api.testChannel(id);
      setTests((t) => ({ ...t, [id]: result }));
    } catch (e) {
      setTests((t) => ({ ...t, [id]: { ok: false, latencyMs: 0 } }));
      toast(errorMessage(e), "err");
    }
  }

  async function sendInvite() {
    if (!invite.email.trim()) return toast("Indiquez un email", "err");
    try {
      const r = await api.invite({ ...invite, email: invite.email.trim(), name: invite.name.trim() });
      setInvited(`${r.name} invité·e. Mot de passe temporaire (affiché une seule fois) : ${r.temporaryPassword}`);
      setInvite({ name: "", email: "", role: "agent" });
      load();
    } catch (e) {
      toast(e instanceof Error && e.message === "invalid_state" ? "Cet email existe déjà" : errorMessage(e), "err");
    }
  }

  return (
    <Shell title="Canaux et équipe" sub="Connexions et droits de validation">
      {!channels ? <Loading /> : (
        <div className="stack">
          <div className="grid k4">
            {channels.map((c) => (
              <ChannelCard key={c.id} channel={c} result={tests[c.id]} isAdmin={isAdmin} onTest={() => test(c.id)}
                onConnect={isAdmin && !hosted && c.id === "ch_email" ? connectLocalGmail : undefined}
                connecting={connectingGmail} />
            ))}
          </div>
          {isAdmin && (hosted
            ? <GmailSetup channel={channels.find((channel) => channel.id === 'ch_email')} />
            : <LocalGmailSetup />)}
          <div className="grid k2">
            <div className="card">
              <h2>Équipe</h2>
              <table>
                <thead><tr><th>Nom</th><th>Rôle</th><th>Peut valider</th></tr></thead>
                <tbody>
                  {team.map((m) => (
                    <tr key={m.id}><td><strong>{m.name}</strong><div className="muted small">{m.email}</div></td><td>{ROLE[m.role]}</td><td>{m.canValidate}</td></tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="card stack">
              <h2 style={{ margin: 0 }}>Inviter un membre</h2>
              {isAdmin ? (
                <>
                  <div className="grid k2">
                    <input type="text" placeholder="Nom" value={invite.name} onChange={(e) => setInvite({ ...invite, name: e.target.value })} />
                    <input type="email" placeholder="email@boutique.ma" value={invite.email} onChange={(e) => setInvite({ ...invite, email: e.target.value })} />
                  </div>
                  <div className="row">
                    <select value={invite.role} style={{ width: "auto" }} onChange={(e) => setInvite({ ...invite, role: e.target.value as Role })}>
                      <option value="agent">Agent</option>
                      <option value="admin">Administrateur</option>
                    </select>
                    <button className="btn primary" onClick={sendInvite}>Inviter</button>
                  </div>
                  {invited && <div className="banner ok">{invited}</div>}
                </>
              ) : <div className="muted">Réservé aux administrateurs.</div>}
              <div className="banner info small">
                Un agent valide les messages de risque faible à élevé. Seul un administrateur valide un message critique.
                Vérifié par le serveur à chaque validation.
              </div>
            </div>
          </div>
        </div>
      )}
    </Shell>
  );
}

function ChannelCard({ channel, result, isAdmin, onTest, onConnect, connecting }: {
  channel: ChannelInfo; result?: ChannelTest | "pending"; isAdmin: boolean; onTest: () => void;
  onConnect?: () => void; connecting: boolean;
}) {
  const tested = result && result !== "pending" ? result : undefined;
  const status = tested?.ok === false ? "action_required" : channel.status;
  return (
    <div className="card stack">
      <div className="row">
        <ChannelBadge channel={channel.type} />
        <span className="spacer" />
        <span className={`pill ${STATUS[status][0]}`}>{STATUS[status][1]}</span>
      </div>
      <div><strong>{channel.provider}</strong><div className="muted small">{tested?.account ?? channel.account}</div></div>
      <div className="muted small">Dernier message importé · {channel.lastMessageAt ? ago(channel.lastMessageAt) : "—"}</div>
      {channel.details.map((detail) => <div key={detail} className="small muted">{detail}</div>)}
      {onConnect && (
        <button type="button" className="btn primary sm" onClick={onConnect} disabled={connecting}>
          {connecting ? <Spinner /> : channel.status === "connected" ? "Reconnecter Gmail" : "Connecter Gmail"}
        </button>
      )}
      {isAdmin && channel.status === "connected" && (
        <div className="row">
          <button className="btn sm" data-test={channel.id} onClick={onTest} disabled={result === "pending"}>
            Tester la connexion
          </button>
          <span className="small" role="status">
            {result === "pending" ? <Spinner /> : tested &&
              (tested.ok ? `Vérifiée · ${tested.latencyMs} ms` : "Connexion impossible")}
          </span>
        </div>
      )}
      {isAdmin && channel.id === "ch_email" && status !== "connected" && (
        <a className="small" href="#gmail-setup">Configurer Gmail</a>
      )}
    </div>
  );
}

function LocalGmailSetup() {
  return (
    <details className="card gmail-setup">
      <summary>Autoriser un compte Gmail</summary>
      <ol id="gmail-setup">
        <li>Activez l’API Gmail dans Google Cloud et créez un client OAuth de type <strong>Application de bureau</strong>.</li>
        <li>Ajoutez le compte Gmail aux utilisateurs de test si l’application est en mode test.</li>
        <li>Enregistrez le fichier JSON téléchargé dans <code>secrets/gmail_credentials.json</code>.</li>
        <li>Cliquez sur <strong>Connecter Gmail</strong> et autorisez votre boîte dans Google.</li>
      </ol>
    </details>
  );
}

function GmailSetup({ channel }: { channel?: ChannelInfo }) {
  const gmailAccounts=channel?.gmailAccounts;
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{text:string;kind:'ok'|'err'}|null>(null);
  const [origin, setOrigin] = useState('');
  useEffect(() => {
    setOrigin(window.location.origin);
    const params = new URLSearchParams(window.location.search),status=params.get('gmail'),reason=params.get('reason');
    const errors:Record<string,string>={
      oauth_denied:'Autorisation Google annulée. Cliquez sur Connecter Gmail puis acceptez les permissions.',
      oauth_state:'La session Google a expiré ou a été ouverte dans un autre navigateur. Relancez depuis ce même navigateur.',
      oauth_google:'Google a refusé l’autorisation. Relancez la connexion avec l’une des adresses autorisées.',
      oauth_account:'Le compte Google choisi n’est pas autorisé. Sélectionnez l’une des adresses configurées puis réessayez.',
      gmail_client:'Les identifiants Google sont invalides. Vérifiez GOOGLE_CLIENT_ID et GOOGLE_CLIENT_SECRET dans Vercel.',
      gmail_redirect:'L’URI de redirection ne correspond pas à Google Cloud. Vérifiez l’URI autorisée puis réessayez.',
      gmail_code:'Le code Google a expiré ou a déjà été utilisé. Cliquez de nouveau sur Connecter Gmail.',
      gmail_token:'Google a refusé l’échange du code. Relancez la connexion depuis Social Inbox.',
      gmail_api_disabled:'L’API Gmail est désactivée dans le projet Google Cloud. Activez-la puis cliquez de nouveau sur Connecter Gmail.',
      gmail_scope:'Les permissions Gmail sont insuffisantes. Reconnectez le compte et autorisez l’accès à Gmail.',
      gmail_not_authorized:'L’autorisation Gmail a expiré. Reconnectez le compte.',
      gmail_rate_limit:'Gmail a temporairement limité les requêtes. Réessayez dans quelques minutes.',
      gmail_api:'Impossible de joindre Gmail. Vérifiez que l’API Gmail est activée puis réessayez.'
    };
    if (status === 'connected') setNotice({text:reason==='temporary'?'Gmail est connecté temporairement. Google n’a pas fourni de renouvellement automatique ; reconnectez-vous si la session expire.':'Gmail est connecté. Les nouveaux messages non lus seront synchronisés.',kind:'ok'});
    if (status === 'error') setNotice({text:errors[reason||'']||'Autorisation Gmail annulée ou invalide. Réessayez avec le compte souhaité.',kind:'err'});
  }, []);
  async function connect(account?: string) {
    setBusy(true); setNotice(null);
    try {
      const token = getToken();
      const res = await fetch('/api/v1/integrations/gmail/start'+(account?'?account='+encodeURIComponent(account):''),{cache:'no-store',credentials:'same-origin',headers:token?{Authorization:`Bearer ${token}`}:{}});
      const data = await res.json();
      if (!res.ok) {
        const message = data.detail === 'secure_admin_required'
          ? 'Définissez APP_ADMIN_PASSWORD dans Vercel, puis reconnectez-vous avec ce mot de passe.'
          : data.detail === 'gmail_not_configured'
            ? 'Ajoutez GOOGLE_CLIENT_ID et GOOGLE_CLIENT_SECRET dans Vercel avant de connecter Gmail.'
            : data.detail === 'gmail_account_not_allowed'
              ? 'Cette adresse Gmail n’est pas autorisée dans la configuration.'
              : 'Impossible de démarrer l’autorisation Gmail.';
        setNotice({text:message,kind:'err'}); return;
      }
      window.location.assign(data.url);
    } catch { setNotice({text:'Impossible de joindre le serveur. Réessayez.',kind:'err'}); }
    finally { setBusy(false); }
  }
  return (
    <section className="card stack gmail-setup" id="gmail-setup">
      <div className="row"><h2 style={{margin:0}}>Connecter Gmail et Telegram</h2><span className="spacer" /><span className="pill accent">Intégrations réelles</span></div>
      {notice && <div className={`banner ${notice.kind}`} role="status">{notice.text}</div>}
      <div className="grid k2">
        <div className="stack">
          <h3 style={{margin:0}}>Gmail</h3>
          <p className="muted small">Le compte Gmail connecté à Arena est distinct de l’autorisation du site public. Vous pouvez autoriser plusieurs comptes ici ; connectez chaque adresse séparément.</p>
          <button className="btn primary" type="button" onClick={() => connect()} disabled={busy}>{busy ? <Spinner /> : 'Connecter Gmail'}</button>
          {!!gmailAccounts?.configured.length && <div className="stack">
            {gmailAccounts.configured.map((account) => {
              const connected=gmailAccounts.connected.includes(account);
              return <div key={account} className="row"><span className="small">{account}</span><span className="spacer" /><span className={`pill ${connected?'ok':'warn'}`}>{connected?'Connecté':'À connecter'}</span><button className="btn sm" type="button" onClick={() => connect(account)} disabled={busy}>{connected?'Reconnecter':'Connecter ce compte'}</button></div>;
            })}
          </div>}
          <details>
            <summary>Configuration Google Cloud / Vercel</summary>
            <ol className="small">
              <li><a href="https://console.cloud.google.com/apis/library/gmail.googleapis.com" target="_blank" rel="noreferrer">Activez l’API Gmail</a> et créez un client OAuth de type <strong>Application Web</strong>.</li>
              <li>Ajoutez cette URI de redirection autorisée : <code>{origin ? `${origin}/api/v1/integrations/gmail/callback` : '/api/v1/integrations/gmail/callback'}</code>.</li>
              <li>Dans Vercel, ajoutez <code>GOOGLE_CLIENT_ID</code> et <code>GOOGLE_CLIENT_SECRET</code> (secret), puis redéployez.</li>
              <li>Si le consentement Google est en mode test, ajoutez chaque adresse Gmail aux utilisateurs de test.</li>
            </ol>
          </details>
        </div>
        <div className="stack">
          <h3 style={{margin:0}}>Telegram</h3>
          <p className="muted small">Créez un bot avec <strong>@BotFather</strong> puis ajoutez son token comme variable secrète <code>TELEGRAM_BOT_TOKEN</code> dans Vercel.</p>
          <p className="muted small">La synchronisation s’effectue pendant l’ouverture de l’application. Le bot ne doit pas avoir de webhook déjà configuré.</p>
          <details>
            <summary>Configuration et sécurité</summary>
            <ol className="small">
              <li>Ajoutez aussi <code>APP_ADMIN_PASSWORD</code> dans Vercel pour protéger les messages réels.</li>
              <li>Connectez-vous avec l’adresse administrateur et ce mot de passe ; le bouton Admin de démonstration est alors désactivé.</li>
              <li>Après le déploiement, utilisez <strong>Tester la connexion</strong> puis envoyez un message au bot.</li>
            </ol>
          </details>
        </div>
      </div>
    </section>
  );
}
