"use client";

import { useCallback, useEffect, useState } from "react";
import { useApp } from "@/components/providers";
import { Shell } from "@/components/Shell";
import { ChannelBadge, Kpi, Loading, Spinner, Toggle } from "@/components/ui";
import { api, errorMessage, SpamItem, SpamSettings, SpamSummary, SpamTab } from "@/lib/api";

const TABS: [SpamTab, string][] = [["suspect", "Suspects"], ["spam", "Publicité"], ["quarantine", "Quarantaine"], ["newsletter", "Newsletters"]];
const SETTINGS: [keyof SpamSettings, string][] = [
  ["neverReplyNoreply", "Ne jamais répondre aux adresses no-reply"],
  ["deleteAfter30Days", "Supprimer le spam après 30 jours"],
  ["blockExecutables", "Bloquer les pièces jointes exécutables"],
  ["alertOnBurst", "Alerter en cas de vague de spam"],
];

export default function SpamPage() {
  const { user, version, toast, refreshCounters } = useApp();
  const [tab, setTab] = useState<SpamTab>("suspect");
  const [summary, setSummary] = useState<SpamSummary | null>(null);
  const [items, setItems] = useState<SpamItem[] | null>(null);
  const [blocklist, setBlocklist] = useState<{ id: number; value: string; type: string }[]>([]);
  const [allow, setAllow] = useState(0);
  const [settings, setSettings] = useState<SpamSettings | null>(null);
  const [newBlock, setNewBlock] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const isAdmin = user?.role === "admin";

  const load = useCallback(async () => {
    const [s, b, a, st, list] = await Promise.all([
      api.spamSummary(), api.blocklist(), api.allowlistCount(), api.spamSettings(), api.spamMessages(tab),
    ]);
    setSummary(s); setBlocklist(b); setAllow(a.count); setSettings(st); setItems(list.items);
  }, [tab]);

  useEffect(() => { if (user) load().catch((e) => toast(errorMessage(e), "err")); }, [user, load, version, toast]);

  async function run(key: string, fn: () => Promise<void>) {
    setBusy(key);
    try { await fn(); await load(); refreshCounters(); } catch (e) { toast(errorMessage(e), "err"); } finally { setBusy(null); }
  }

  return (
    <Shell title="Spam" sub="Messages filtrés avant l'IA : ni brouillon ni réponse">
      {!summary || !settings ? <Loading /> : (
        <div className="stack">
          <div className="grid k5">
            <Kpi label="Bloqués aujourd'hui" value={summary.blockedToday} />
            <Kpi label="Filtrés avant l'IA" value={`${summary.filteredBeforeAiRate} %`} hint="sur 30 jours" />
            <Kpi label="Suspects à vérifier" value={summary.suspectsToReview} />
            <Kpi label="Faux positifs" value={`${summary.falsePositiveRate30d} %`} hint="corrigés « Pas du spam », 30 j" />
            <Kpi label="En quarantaine" value={summary.quarantined} hint="phishing" />
          </div>
          <div className="card">
            <div className="tabs">
              {TABS.map(([t, label]) => (
                <button key={t} data-tab={t} className={`tab ${tab === t ? "active" : ""}`} onClick={() => setTab(t)}>
                  {label} ({summary.tabCounts[t]})
                </button>
              ))}
            </div>
            {!items ? <Loading /> : items.length === 0 ? <div className="empty">Rien dans cet onglet.</div> : (
              <table>
                <thead><tr><th>Expéditeur</th><th>Canal</th><th>Verdict</th><th>Score</th><th>Raison</th><th>Aperçu</th><th /></tr></thead>
                <tbody>
                  {items.map((m) => (
                    <tr key={m.id}>
                      <td><strong>{m.sender}</strong></td>
                      <td><ChannelBadge channel={m.channel} /></td>
                      <td><span className={`pill ${m.verdict === "phishing" ? "bad" : "warn"}`}>{m.senderLabel}</span></td>
                      <td>{m.score}</td>
                      <td className="muted">{m.reason}</td>
                      <td className="muted small" style={{ maxWidth: 280 }}>{m.preview}</td>
                      <td style={{ textAlign: "right", whiteSpace: "nowrap" }}>
                        <button className="btn sm" data-notspam={m.id} disabled={!!busy}
                          onClick={() => run(`ns-${m.id}`, async () => {
                            await api.notSpam(m.id);
                            toast("Remis dans la boîte de réception avec un brouillon. Correction enregistrée pour le prochain entraînement.", "ok");
                          })}>
                          {busy === `ns-${m.id}` ? <Spinner /> : "Pas du spam"}
                        </button>{" "}
                        <button className="btn sm danger" disabled={!!busy}
                          onClick={() => run(`bl-${m.id}`, async () => { const r = await api.block(m.id); toast(`${r.value} bloqué`, "ok"); })}>
                          Bloquer
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
          <div className="grid k2">
            <div className="card">
              <h2>Liste de blocage</h2>
              <div className="row" style={{ marginBottom: 10 }}>
                <input type="text" placeholder="domaine.com ou @pseudo" value={newBlock} onChange={(e) => setNewBlock(e.target.value)} style={{ flex: 1 }} />
                <button className="btn" disabled={!newBlock.trim() || !!busy}
                  onClick={() => run("add", async () => { await api.addBlock(newBlock.trim()); setNewBlock(""); toast("Ajouté à la liste de blocage", "ok"); })}>
                  Bloquer
                </button>
              </div>
              {blocklist.length === 0 ? <div className="muted">Aucun expéditeur bloqué.</div> : (
                <table><tbody>
                  {blocklist.map((b) => (
                    <tr key={b.id}>
                      <td>{b.value}</td>
                      <td className="muted">{b.type === "domain" ? "Domaine" : "Expéditeur"}</td>
                      <td style={{ textAlign: "right" }}>
                        <button className="btn sm" onClick={() => run(`rm-${b.id}`, () => api.removeBlock(b.id).then(() => undefined))}>Retirer</button>
                      </td>
                    </tr>
                  ))}
                </tbody></table>
              )}
              <div className="muted small" style={{ marginTop: 10 }}>
                {allow} contact{allow > 1 ? "s" : ""} protégé{allow > 1 ? "s" : ""} (déjà répondu).
              </div>
            </div>
            <div className="card">
              <h2>Réglages {!isAdmin && <span className="muted small">(administrateur)</span>}</h2>
              <table><tbody>
                {SETTINGS.map(([key, label]) => (
                  <tr key={key}>
                    <td>{label}</td>
                    <td style={{ width: 60 }}>
                      <Toggle checked={settings[key]} disabled={!isAdmin}
                        onChange={(v) => run("settings", async () => { await api.saveSpamSettings({ ...settings, [key]: v }); toast("Réglages enregistrés", "ok"); })} />
                    </td>
                  </tr>
                ))}
              </tbody></table>
            </div>
          </div>
        </div>
      )}
    </Shell>
  );
}
