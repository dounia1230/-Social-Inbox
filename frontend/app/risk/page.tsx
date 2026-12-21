"use client";

import { useCallback, useEffect, useState } from "react";
import { useApp } from "@/components/providers";
import { Shell } from "@/components/Shell";
import { HBar, Loading, RiskPill, Toggle } from "@/components/ui";
import { api, errorMessage, RiskLevel, RiskPolicy, RiskRule, RiskStats } from "@/lib/api";
import { minutes, RISK, RISK_LEVELS, ROLE } from "@/lib/format";

export default function RiskPage() {
  const { user, version, toast } = useApp();
  const [policies, setPolicies] = useState<RiskPolicy[] | null>(null);
  const [rules, setRules] = useState<RiskRule[]>([]);
  const [stats, setStats] = useState<RiskStats | null>(null);
  const [form, setForm] = useState<{ kind: "keywords" | "amount_gt"; value: string; forcedLevel: RiskLevel }>({
    kind: "keywords", value: "", forcedLevel: "critical",
  });
  const isAdmin = user?.role === "admin";

  const load = useCallback(async () => {
    const [p, r, s] = await Promise.all([api.riskPolicies(), api.riskRules(), api.riskStats()]);
    setPolicies(p); setRules(r); setStats(s);
  }, []);
  useEffect(() => { if (user) load().catch((e) => toast(errorMessage(e), "err")); }, [user, load, version, toast]);

  async function toggle(rule: RiskRule, active: boolean) {
    try { await api.toggleRiskRule(rule.id, active); toast(`Règle ${active ? "activée" : "désactivée"}`, "ok"); }
    catch (e) { toast(errorMessage(e), "err"); }
    load();
  }

  async function addRule() {
    if (!form.value.trim()) return toast("Indiquez la condition", "err");
    try { await api.addRiskRule({ ...form, value: form.value.trim() }); setForm({ ...form, value: "" }); toast("Règle ajoutée", "ok"); load(); }
    catch (e) { toast(errorMessage(e), "err"); }
  }

  return (
    <Shell title="Risque et politiques" sub="Qui valide quoi, règles qui forcent un niveau">
      {!policies || !stats ? <Loading /> : (
        <div className="stack">
          <div className="banner info">
            Le niveau final = max(modèle M2, règles dures, niveau déjà atteint dans la conversation). Il ne baisse jamais,
            monte en cas de doute, et aucun message n'est envoyé sans validation humaine.
          </div>
          <div className="card">
            <h2>Politique par niveau</h2>
            <table>
              <thead><tr><th>Niveau</th><th>Exemples</th><th>Qui valide</th><th>Envoi automatique</th><th>Délai cible</th><th>Alertes</th></tr></thead>
              <tbody>
                {policies.map((p) => (
                  <tr key={p.level}>
                    <td><RiskPill level={p.level} /></td>
                    <td>{p.examples}</td>
                    <td>{ROLE[p.validator]}{p.validator === "agent" ? " ou admin" : " uniquement"}</td>
                    <td>Jamais</td>
                    <td>{minutes(p.targetMinutes)}</td>
                    <td className="muted">{p.alerts.length ? p.alerts.join(" + ") : "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="grid k2">
            <div className="card">
              <h2>Règles dures</h2>
              <table>
                <thead><tr><th>Condition</th><th>Niveau forcé</th><th>Active</th></tr></thead>
                <tbody>
                  {rules.map((r) => (
                    <tr key={r.id}>
                      <td>{r.condition}</td>
                      <td><RiskPill level={r.forcedLevel} /></td>
                      <td><Toggle checked={r.active} disabled={!isAdmin} onChange={(v) => toggle(r, v)} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {isAdmin ? (
                <div className="stack" style={{ marginTop: 14 }}>
                  <h3>Ajouter une règle</h3>
                  <div className="grid k3">
                    <select value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value as "keywords" | "amount_gt" })}>
                      <option value="keywords">Mots-clés</option>
                      <option value="amount_gt">Montant supérieur à (MAD)</option>
                    </select>
                    <input type="text" value={form.value} placeholder={form.kind === "amount_gt" ? "10000" : "huissier, police"}
                      onChange={(e) => setForm({ ...form, value: e.target.value })} />
                    <select value={form.forcedLevel} onChange={(e) => setForm({ ...form, forcedLevel: e.target.value as RiskLevel })}>
                      {(["medium", "high", "critical"] as RiskLevel[]).map((l) => <option key={l} value={l}>{RISK[l]}</option>)}
                    </select>
                  </div>
                  <div><button className="btn primary" onClick={addRule}>Ajouter</button></div>
                </div>
              ) : <div className="muted small" style={{ marginTop: 10 }}>Seul un administrateur peut modifier les règles.</div>}
            </div>
            <div className="card">
              <h2>Sur 7 jours</h2>
              {RISK_LEVELS.map((lv) => <HBar key={lv} label={RISK[lv]} value={stats.distribution[lv]} tone={lv} />)}
              <table style={{ marginTop: 12 }}>
                <tbody>
                  <tr><td>Messages relevés par un humain (risque sous-estimé)</td><td><strong>{stats.quality.missedRiskRate} %</strong></td></tr>
                  <tr><td>Messages corrigés par un humain</td><td><strong>{stats.quality.humanCorrectedRate} %</strong></td></tr>
                  <tr><td>Messages faibles vérifiés par semaine</td><td><strong>{stats.quality.lowCheckedPerWeek}</strong></td></tr>
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}
    </Shell>
  );
}
