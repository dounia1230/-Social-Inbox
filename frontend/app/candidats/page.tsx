"use client";
// Candidats: CV received by email, matched with open positions.
// Out of the 30 December scope (CLAUDE.md): demonstration data only, nothing is
// stored or sent. It shows how the same inbox could serve HR.

import { useMemo, useState } from "react";
import { Shell } from "@/components/Shell";
import { Kpi, Meter } from "@/components/ui";

type Candidate = {
  id: string; name: string; offer: string; receivedAt: string; skills: string[]; missing: string[];
  match: number; experience: string; status: "nouveau" | "présélectionné" | "entretien" | "refusé";
};

const OFFERS = ["Data Scientist junior", "Agent service client bilingue", "Développeur·se Full-Stack"];

const DEMO: Candidate[] = [
  { id: "c1", name: "Salma E.", offer: OFFERS[0], receivedAt: "2026-12-18", skills: ["Python", "scikit-learn", "SQL", "MLflow"], missing: ["Spark"], match: 91, experience: "Stage 6 mois en NLP", status: "entretien" },
  { id: "c2", name: "Hamza R.", offer: OFFERS[0], receivedAt: "2026-12-19", skills: ["Python", "Pandas", "Power BI"], missing: ["MLOps", "Docker"], match: 68, experience: "Projets académiques", status: "présélectionné" },
  { id: "c3", name: "Nadia K.", offer: OFFERS[1], receivedAt: "2026-12-17", skills: ["Français", "Anglais", "Zendesk", "Darija"], missing: [], match: 94, experience: "3 ans en centre d'appels", status: "entretien" },
  { id: "c4", name: "Mehdi B.", offer: OFFERS[2], receivedAt: "2026-12-20", skills: ["React", "Next.js", "FastAPI", "PostgreSQL"], missing: ["Tests e2e"], match: 86, experience: "2 ans en startup", status: "nouveau" },
  { id: "c5", name: "Julie M.", offer: OFFERS[1], receivedAt: "2026-12-20", skills: ["Français", "Excel"], missing: ["Anglais", "Outils de ticketing"], match: 47, experience: "1 an en boutique", status: "nouveau" },
  { id: "c6", name: "Omar T.", offer: OFFERS[2], receivedAt: "2026-12-16", skills: ["Vue.js", "Node.js"], missing: ["React", "Python"], match: 52, experience: "Freelance", status: "refusé" },
];

const STATUS_TONE: Record<Candidate["status"], string> = {
  nouveau: "accent", "présélectionné": "warn", entretien: "ok", "refusé": "bad",
};

export default function CandidatsPage() {
  const [offer, setOffer] = useState("");
  const [list, setList] = useState(DEMO);
  const shown = useMemo(() => list.filter((c) => !offer || c.offer === offer).sort((a, b) => b.match - a.match), [list, offer]);
  const setStatus = (id: string, status: Candidate["status"]) => setList((l) => l.map((c) => (c.id === id ? { ...c, status } : c)));

  return (
    <Shell title="Candidats" sub="CV reçus par email, rapprochés des offres ouvertes">
      <div className="stack">
        <div className="banner info">
          <span className="demo-tag">Démonstration</span>{" "}
          Écran hors périmètre du 30 décembre : données fictives, rien n'est enregistré ni envoyé. Il montre comment la même
          boîte de réception pourrait trier les candidatures (extraction des compétences, score d'adéquation, revue RH humaine).
        </div>
        <div className="grid k4">
          <Kpi label="Candidatures" value={list.length} hint="7 derniers jours" />
          <Kpi label="À examiner" value={list.filter((c) => c.status === "nouveau").length} />
          <Kpi label="Entretiens" value={list.filter((c) => c.status === "entretien").length} />
          <Kpi label="Offres ouvertes" value={OFFERS.length} />
        </div>
        <div className="row">
          <button className={`chip ${offer === "" ? "active" : ""}`} onClick={() => setOffer("")}>Toutes les offres</button>
          {OFFERS.map((o) => <button key={o} className={`chip ${offer === o ? "active" : ""}`} onClick={() => setOffer(o)}>{o}</button>)}
        </div>
        <div className="card">
          <table>
            <thead><tr><th>Candidat</th><th>Offre</th><th>Adéquation</th><th>Compétences trouvées</th><th>Manquantes</th><th>Statut</th></tr></thead>
            <tbody>
              {shown.map((c) => (
                <tr key={c.id}>
                  <td><strong>{c.name}</strong><div className="muted small">{c.experience} · reçu le {new Date(c.receivedAt).toLocaleDateString("fr-FR")}</div></td>
                  <td>{c.offer}</td>
                  <td style={{ width: 120 }}><strong>{c.match} %</strong><Meter value={c.match} /></td>
                  <td><div className="sources">{c.skills.map((s) => <span key={s} className="source">{s}</span>)}</div></td>
                  <td className="muted small">{c.missing.join(", ") || "—"}</td>
                  <td>
                    <select value={c.status} onChange={(e) => setStatus(c.id, e.target.value as Candidate["status"])} style={{ width: 150 }}>
                      {(Object.keys(STATUS_TONE) as Candidate["status"][]).map((s) => <option key={s} value={s}>{s}</option>)}
                    </select>
                    <div style={{ marginTop: 4 }}><span className={`pill ${STATUS_TONE[c.status]}`}>{c.status}</span></div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </Shell>
  );
}
