"use client";

import { useEffect, useState } from "react";
import { useApp } from "@/components/providers";
import { Shell } from "@/components/Shell";
import { Bars, HBar, Kpi, Loading, RiskPill } from "@/components/ui";
import { api, errorMessage, Stats } from "@/lib/api";
import { CHANNEL, minutes, pct, RISK, RISK_LEVELS } from "@/lib/format";

export default function StatsPage() {
  const { user, version, toast } = useApp();
  const [days, setDays] = useState(7);
  const [s, setS] = useState<Stats | null>(null);

  useEffect(() => {
    if (user) api.stats(days).then(setS).catch((e) => toast(errorMessage(e), "err"));
  }, [user, days, version, toast]);

  const delta = s && s.firstResponseMinutes.current != null && s.firstResponseMinutes.previous != null
    ? s.firstResponseMinutes.current - s.firstResponseMinutes.previous : null;

  return (
    <Shell title="Statistiques" sub="Activité, qualité des brouillons et délais"
      actions={[7, 30].map((n) => (
        <button key={n} className={`chip ${days === n ? "active" : ""}`} onClick={() => setDays(n)}>{n} jours</button>
      ))}>
      {!s ? <Loading /> : (
        <div className="stack">
          <div className="grid k4">
            <Kpi label="Première réponse (moyenne)" value={minutes(s.firstResponseMinutes.current)}
              hint={delta == null ? "pas de période précédente" : `${delta <= 0 ? "▼" : "▲"} ${minutes(Math.abs(delta))} vs période précédente`} />
            <Kpi label="Brouillons acceptés tels quels" value={`${s.drafts.acceptedRate} %`}
              hint={`${s.drafts.modifiedRate} % modifiés · ${s.drafts.rejectedRate} % rejetés`} />
            <Kpi label="Messages traités" value={s.processed.total} hint={`dont ${s.processed.spamToday} spam aujourd'hui`} />
            <Kpi label="Délais respectés" value={pct(s.slaRespected.overall)} hint={`${pct(s.slaRespected.critical)} sur les critiques`} />
          </div>
          <div className="grid k2">
            <div className="card">
              <h2>Messages par jour</h2>
              <Bars data={s.byDay.map((d) => ({
                label: new Date(d.date).toLocaleDateString("fr-FR", { day: "numeric", month: "numeric" }), value: d.count,
              }))} />
            </div>
            <div className="card">
              <h2>Répartition par risque</h2>
              {RISK_LEVELS.map((lv) => <HBar key={lv} label={RISK[lv]} value={s.byRisk[lv]} tone={lv} />)}
              <h2 style={{ marginTop: 16 }}>Par canal</h2>
              {s.byChannel.length ? s.byChannel.map((c) => <HBar key={c.channel} label={CHANNEL[c.channel] ?? c.channel} value={c.rate} />)
                : <div className="muted">Aucun message.</div>}
            </div>
          </div>
          <div className="grid k2">
            <div className="card">
              <h2>Délai de réponse par niveau</h2>
              <table>
                <thead><tr><th>Niveau</th><th>Délai moyen</th><th>Dans l'objectif</th></tr></thead>
                <tbody>
                  {s.responseTimeByRisk.map((r) => (
                    <tr key={r.level}><td><RiskPill level={r.level} /></td><td>{minutes(r.avgMinutes)}</td><td>{pct(r.inTargetRate)}</td></tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="card">
              <h2>Qualité de la classification</h2>
              <table>
                <thead><tr><th>Catégorie</th><th>Précision</th><th>Corrections</th></tr></thead>
                <tbody>
                  {s.classificationQuality.map((c) => (
                    <tr key={c.category}>
                      <td>{c.category}</td><td>{c.precision} %</td>
                      <td>{c.corrections}{c.advice && <span className="muted small"> · {c.advice}</span>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}
    </Shell>
  );
}
