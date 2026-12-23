"use client";

import { useCallback, useEffect, useState } from "react";
import { useApp } from "@/components/providers";
import { Shell } from "@/components/Shell";
import { ChannelBadge, Loading, Spinner } from "@/components/ui";
import { api, ChannelInfo, ChannelTest, errorMessage, Member, Role } from "@/lib/api";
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
  const isAdmin = user?.role === "admin";

  const load = useCallback(async () => {
    const [c, t] = await Promise.all([api.channels(), api.team()]);
    setChannels(c); setTeam(t);
  }, []);
  useEffect(() => { if (user) load().catch((e) => toast(errorMessage(e), "err")); }, [user, load, version, toast]);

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
              <ChannelCard key={c.id} channel={c} result={tests[c.id]} isAdmin={isAdmin} onTest={() => test(c.id)} />
            ))}
          </div>
          {isAdmin && <GmailSetup />}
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

function ChannelCard({ channel, result, isAdmin, onTest }: {
  channel: ChannelInfo; result?: ChannelTest | "pending"; isAdmin: boolean; onTest: () => void;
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

function GmailSetup() {
  return (
    <details className="card gmail-setup">
      <summary>Autoriser un compte Gmail</summary>
      <ol id="gmail-setup">
        <li>Activez l’API Gmail dans Google Cloud et créez un client OAuth de type <strong>Application de bureau</strong>.</li>
        <li>Ajoutez le compte Gmail aux utilisateurs de test si l’application est en mode test.</li>
        <li>Enregistrez le fichier JSON téléchargé dans <code>secrets/gmail_credentials.json</code>.</li>
        <li>Depuis le dossier du projet, exécutez <code>poetry run python backend/services/channel-service/channel/gmail_auth.py</code>,
          puis autorisez le compte dans Google.</li>
        <li>Exécutez <code>docker compose restart channel-service channel-poller</code>, puis actualisez cette page et testez la connexion.</li>
      </ol>
    </details>
  );
}
