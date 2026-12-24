"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { Shell } from "@/components/Shell";
import { useApp } from "@/components/providers";
import { Loading } from "@/components/ui";
import { api, Candidate, CandidateDecision, downloadPdf, errorMessage } from "@/lib/api";
import { dateTime } from "@/lib/format";

export default function CandidatsPage() {
  const { user, version, toast } = useApp();
  const [candidates, setCandidates] = useState<Candidate[] | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const isAdmin = user?.role === "admin";

  const load = useCallback(async () => {
    try {
      setCandidates(await api.candidates());
      setError("");
    } catch (err) {
      setError(errorMessage(err));
    }
  }, []);

  useEffect(() => { if (isAdmin) void load(); }, [isAdmin, load, version]);

  async function act(candidate: Candidate, decision?: CandidateDecision) {
    setBusy(candidate.id);
    try {
      if (decision) {
        await api.reviewCandidate(candidate.id, decision);
        await load();
      } else {
        await downloadPdf(candidate);
      }
    } catch (err) {
      toast(errorMessage(err), "err");
    } finally {
      setBusy(null);
    }
  }

  return (
    <Shell title="Candidats" sub="CV Gmail à examiner">
      {!isAdmin ? <div className="banner info">Accès réservé aux administrateurs.</div>
        : error ? <div className="banner critical" role="alert">{error}</div>
        : !candidates ? <Loading />
        : candidates.length === 0 ? <div className="card empty">Aucun CV à examiner.</div>
        : <div className="card">
          <table>
            <thead><tr><th>Expéditeur</th><th>Document</th><th>Reçu le</th><th>Statut</th><th>Revue</th></tr></thead>
            <tbody>
              {candidates.map((candidate) => (
                <tr key={candidate.id}>
                  <td>
                    <strong>{candidate.contactName}</strong>
                    <div className="muted small">{candidate.subject}</div>
                  </td>
                  <td>{candidate.filename}</td>
                  <td>{dateTime(candidate.receivedAt)}</td>
                  <td>
                    {candidate.candidateStatus === "confirmed"
                      ? <span className="pill ok">CV confirmé</span>
                      : <span className="pill warn">À confirmer</span>}
                  </td>
                  <td>
                    <div className="row">
                      <Link href={`/inbox/?id=${encodeURIComponent(candidate.messageId)}`}>Voir l’e-mail</Link>
                      <button className="btn sm" disabled={busy !== null} onClick={() => void act(candidate)}>Télécharger</button>
                      {candidate.candidateStatus === "suggested" && (
                        <>
                          <button className="btn sm primary" disabled={busy !== null}
                            onClick={() => void act(candidate, "confirmed")}>Confirmer le CV</button>
                          <button className="btn sm" disabled={busy !== null}
                            onClick={() => void act(candidate, "dismissed")}>Écarter</button>
                        </>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>}
    </Shell>
  );
}
