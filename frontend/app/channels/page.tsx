"use client";

import { useCallback, useEffect, useState } from "react";
import { useApp } from "@/components/providers";
import { Shell } from "@/components/Shell";
import { ChannelBadge, Loading, Spinner } from "@/components/ui";
import { api, ChannelInfo, errorMessage, Member, Role } from "@/lib/api";
import { ago, ROLE } from "@/lib/format";

const STATUS: Record<ChannelInfo["status"], [string, string]> = {
  connected: ["ok", "Connecté"], action_required: ["warn", "Action requise"], disconnected: ["bad", "Déconnecté"],
};

export default function ChannelsPage() {
  const { user, version, toast } = useApp();
  const [channels, setChannels] = useState<ChannelInfo[] | null>(null);
  const [team, setTeam] = useState<Member[]>([]);
  const [tests, setTests] = useState<Record<string, string>>({});
  const [invite, setInvite] = useState<{ name: string; email: string; role: Role }>({ name: "", email: "", role: "agent" });
  const [invited, setInvited] = useState<string | null>(null);
  const isAdmin = user?.role === "admin";

  const load = useCallback(async () => {
    const [c, t] = await Promise.all([api.channels(), api.team()]);
    setChannels(c); setTeam(t);
  }, []);
  useEffect(() => { if (user) load().catch((e) => toast(errorMessage(e), "err")); }, [user, load, version, toast]);

  async function test(id: string) {
    setTests((t) => ({ ...t, [id]: "…" }));
    try {
      const r = await api.testChannel(id);
      setTests((t) => ({ ...t, [id]: r.ok ? `OK · ${r.latencyMs} ms` : "Échec" }));
    } catch (e) { toast(errorMessage(e), "err"); }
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
              <div key={c.id} className="card stack" style={{ gap: 8 }}>
                <div className="row"><ChannelBadge channel={c.type} /><span className="spacer" /><span className={`pill ${STATUS[c.status][0]}`}>{STATUS[c.status][1]}</span></div>
                <div><strong>{c.provider}</strong><div className="muted small">{c.account}</div></div>
                <div className="muted small">Dernier message : {c.lastMessageAt ? ago(c.lastMessageAt) : "—"}</div>
                {c.details.map((d) => <div key={d} className="small" style={{ color: "var(--medium)" }}>{d}</div>)}
                {isAdmin && c.status === "connected" && (
                  <div className="row">
                    <button className="btn sm" data-test={c.id} onClick={() => test(c.id)}>Tester la connexion</button>
                    <span className="small" id={`t-${c.id}`}>{tests[c.id] === "…" ? <Spinner /> : tests[c.id]}</span>
                  </div>
                )}
              </div>
            ))}
          </div>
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
