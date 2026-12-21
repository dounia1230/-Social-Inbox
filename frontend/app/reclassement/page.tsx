"use client";
// Reclassement: messages whose category M3 is unsure of. A human confirms or
// corrects; each correction becomes a label for Evidently and the next training.

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { useApp } from "@/components/providers";
import { Shell } from "@/components/Shell";
import { ChannelBadge, Loading, Meter, RiskPill } from "@/components/ui";
import { api, errorMessage, MessageItem } from "@/lib/api";
import { ago, CATEGORY_IDS, CATEGORY_LABEL } from "@/lib/format";

const THRESHOLDS = [0.6, 0.8, 0.95];

export default function ReclassementPage() {
  const { user, version, toast } = useApp();
  const [threshold, setThreshold] = useState(0.8);
  const [items, setItems] = useState<MessageItem[] | null>(null);
  const [choice, setChoice] = useState<Record<string, string>>({});
  const [done, setDone] = useState(0);

  const load = useCallback(async () => {
    const r = await api.toReclassify(threshold);
    setItems(r.items);
    setChoice(Object.fromEntries(r.items.map((m) => [m.id, m.category.id])));
  }, [threshold]);
  useEffect(() => { if (user) load().catch((e) => toast(errorMessage(e), "err")); }, [user, load, version, toast]);

  async function confirm(m: MessageItem) {
    const cat = choice[m.id];
    try {
      await api.changeCategory(m.id, cat);
      setDone((n) => n + 1);
      toast(cat === m.category.id ? "Catégorie confirmée" : `Reclassé en ${CATEGORY_LABEL[cat]} : correction enregistrée`, "ok");
      load();
    } catch (e) { toast(errorMessage(e), "err"); }
  }

  return (
    <Shell title="Reclassement" sub="Messages dont le modèle M3 est peu sûr de la catégorie"
      actions={THRESHOLDS.map((t) => (
        <button key={t} className={`chip ${threshold === t ? "active" : ""}`} onClick={() => setThreshold(t)}>
          Confiance &lt; {Math.round(t * 100)} %
        </button>
      ))}>
      <div className="stack">
        <div className="banner info">
          Confirmez ou corrigez la catégorie. Chaque correction est une étiquette humaine : elle alimente le rapport Evidently
          et le prochain entraînement (règle « corrections humaines » du cahier des charges).
          {done > 0 && <strong> {done} correction{done > 1 ? "s" : ""} pendant cette session.</strong>}
        </div>
        <div className="card">
          {!items ? <Loading /> : items.length === 0 ? (
            <div className="empty">Aucun message sous ce seuil de confiance : le modèle est sûr de lui.</div>
          ) : (
            <table>
              <thead><tr><th>Message</th><th>Risque</th><th>Prédiction</th><th>Confiance</th><th>Bonne catégorie</th><th /></tr></thead>
              <tbody>
                {items.map((m) => (
                  <tr key={m.id}>
                    <td style={{ maxWidth: 380 }}>
                      <div className="row"><ChannelBadge channel={m.channel} /><strong>{m.contact.name}</strong><span className="muted small">{ago(m.receivedAt)}</span></div>
                      <div className="muted small" style={{ marginTop: 4 }}>{m.preview}</div>
                      <Link href={`/inbox/?id=${m.id}`} className="small">Ouvrir</Link>
                    </td>
                    <td><RiskPill level={m.risk.level} /></td>
                    <td>{m.category.label}</td>
                    <td style={{ width: 110 }}>{Math.round(m.confidence * 100)} %<Meter value={m.confidence * 100} /></td>
                    <td>
                      <select value={choice[m.id] ?? m.category.id} onChange={(e) => setChoice({ ...choice, [m.id]: e.target.value })}>
                        {CATEGORY_IDS.map((c) => <option key={c} value={c}>{CATEGORY_LABEL[c]}</option>)}
                      </select>
                    </td>
                    <td>
                      <button className="btn sm primary" onClick={() => confirm(m)}>
                        {choice[m.id] === m.category.id ? "Confirmer" : "Reclasser"}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </Shell>
  );
}
