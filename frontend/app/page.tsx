"use client";
// Accueil: what needs attention now, and today's activity.

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { useApp } from "@/components/providers";
import { Shell } from "@/components/Shell";
import { ChannelBadge, Kpi, Loading, RiskPill } from "@/components/ui";
import { api, ApiError, MessageItem, Stats } from "@/lib/api";
import { ago, minutes, pct } from "@/lib/format";

export default function HomePage() {
  const { user, version, counters } = useApp();
  const [urgent, setUrgent] = useState<MessageItem[] | null>(null);
  const [stats, setStats] = useState<Stats | null>(null);
  const gmailCallbackStarted = useRef(false);

  useEffect(() => {
    if (process.env.NEXT_PUBLIC_SOCIAL_INBOX_SERVER === "true" || gmailCallbackStarted.current) return;
    const params = new URLSearchParams(window.location.search);
    const state = params.get("state");
    const code = params.get("code");
    const error = params.get("error");
    if (!state || (!code && !error)) return;
    gmailCallbackStarted.current = true;
    window.history.replaceState(window.history.state, "", "/");
    api.completeLocalGmail({ state, code: code || undefined, error: error || undefined })
      .then(() => window.location.replace("/channels/?gmail=connected"))
      .catch((err) => {
        if (err instanceof ApiError && err.status === 401) return;
        const query = new URLSearchParams({ gmail: "error", reason: err instanceof ApiError ? err.detail : "gmail_oauth_failed" });
        window.location.replace(`/channels/?${query}`);
      });
  }, []);

  useEffect(() => {
    if (!user) return;
    api.messages({ filter: "to_validate", pageSize: 6 }).then((r) => setUrgent(r.items)).catch(() => setUrgent([]));
    api.stats(7).then(setStats).catch(() => {});
  }, [user, version]);

  const hour = new Date().getHours();
  const hello = hour < 18 ? "Bonjour" : "Bonsoir";

  return (
    <Shell title={`${hello} ${user?.name ?? ""}`} sub="Ce qui demande votre attention maintenant">
      <div className="stack">
        <div className="grid k4">
          <Kpi label="À valider" value={counters.toValidate} hint="brouillons en attente d'un humain" />
          <Kpi label="Dans la boîte" value={counters.inbox} hint="hors spam" />
          <Kpi label="Spam filtré" value={counters.spam} hint="sans brouillon ni réponse" />
          <Kpi label="Canaux connectés" value={counters.channelsOnline} hint="Email, Telegram" />
        </div>
        <div className="grid k2">
          <div className="card home-list">
            <div className="row">
              <h2 style={{ margin: 0 }}>Priorités à valider</h2>
              <span className="spacer" />
              <Link href="/inbox/?filter=to_validate" className="small">Tout voir</Link>
            </div>
            {urgent === null ? <Loading /> : urgent.length === 0 ? (
              <div className="empty">Rien à valider. {user?.role === "admin" && "Utilisez « Simuler un message client » pour une démo."}</div>
            ) : urgent.map((m) => (
              <Link key={m.id} href={`/inbox/?id=${m.id}`} className="row-item">
                <RiskPill level={m.risk.level} />
                <ChannelBadge channel={m.channel} />
                <span style={{ minWidth: 0, flex: 1 }}>
                  <strong className="name">{m.contact.name}</strong>
                  <div className="muted small" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{m.preview}</div>
                </span>
                <span className="muted small">{ago(m.receivedAt)}</span>
              </Link>
            ))}
          </div>
          <div className="stack">
            <div className="card">
              <h2>Sur 7 jours</h2>
              {!stats ? <Loading /> : (
                <table>
                  <tbody>
                    <tr><td>Messages traités</td><td><strong>{stats.processed.total}</strong></td></tr>
                    <tr><td>Première réponse moyenne</td><td><strong>{minutes(stats.firstResponseMinutes.current)}</strong></td></tr>
                    <tr><td>Brouillons acceptés tels quels</td><td><strong>{stats.drafts.acceptedRate} %</strong></td></tr>
                    <tr><td>Délais respectés</td><td><strong>{pct(stats.slaRespected.overall)}</strong></td></tr>
                  </tbody>
                </table>
              )}
            </div>
            <div className="card">
              <h2>Comment ça marche</h2>
              <ol className="steps">
                <li>Un message arrive (Gmail, Telegram) et apparaît en temps réel.</li>
                <li>L'IA détecte le spam, estime le risque et la catégorie.</li>
                <li>Un brouillon est rédigé à partir de la base de connaissances (RAG).</li>
                <li>Un humain valide, modifie ou rejette : rien ne part sans lui.</li>
                <li>La réponse part sur le canal d'origine ; les corrections améliorent le modèle.</li>
              </ol>
            </div>
          </div>
        </div>
      </div>
    </Shell>
  );
}
