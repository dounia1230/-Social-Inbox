"use client";
// Catégories: the 6 classes of M3, their real volume, and what each one covers.

import Link from "next/link";
import { useEffect, useState } from "react";
import { useApp } from "@/components/providers";
import { Shell } from "@/components/Shell";
import { HBar, Loading } from "@/components/ui";
import { api, errorMessage, Stats } from "@/lib/api";

// What each class covers: this is the annotation guide used for the dataset.
const GUIDE: Record<string, { description: string; examples: string[]; risk: string }> = {
  support: { description: "Problème technique : connexion, application, site, paiement en ligne.",
    examples: ["Je n'arrive pas à me connecter", "Le site affiche une erreur au paiement"], risk: "Faible à moyen" },
  commande: { description: "Suivi, modification ou annulation d'une commande, livraison.",
    examples: ["Où en est ma commande ?", "Je veux changer l'adresse de livraison"], risk: "Moyen" },
  facture: { description: "Facture, reçu, TVA, erreur de montant, double prélèvement.",
    examples: ["Pouvez-vous m'envoyer la facture ?", "J'ai été débité deux fois"], risk: "Moyen (élevé si gros montant)" },
  reclamation: { description: "Insatisfaction : produit abîmé, retard, demande de remboursement, menace juridique.",
    examples: ["Colis arrivé cassé, je veux être remboursé", "Mon avocat vous contactera"], risk: "Élevé à critique" },
  vente: { description: "Avant-vente : prix, devis, remise, disponibilité, achat en gros.",
    examples: ["Quel est le prix pour 20 unités ?", "Faites-vous une remise étudiant ?"], risk: "Faible à moyen" },
  question: { description: "Informations générales : horaires, adresse, remerciements.",
    examples: ["Quels sont vos horaires samedi ?", "Merci pour votre aide !"], risk: "Faible" },
};

export default function CategoriesPage() {
  const { user, version, toast } = useApp();
  const [cats, setCats] = useState<{ id: string; label: string; count: number }[] | null>(null);
  const [quality, setQuality] = useState<Stats["classificationQuality"]>([]);

  useEffect(() => {
    if (!user) return;
    api.categories().then(setCats).catch((e) => toast(errorMessage(e), "err"));
    api.stats(30).then((s) => setQuality(s.classificationQuality)).catch(() => {});
  }, [user, version, toast]);

  const total = Math.max(1, (cats ?? []).reduce((n, c) => n + c.count, 0));

  return (
    <Shell title="Catégories" sub="Les 6 classes du modèle M3 et ce qu'elles couvrent">
      {!cats ? <Loading /> : (
        <div className="stack">
          <div className="card">
            <h2>Volume par catégorie (hors spam)</h2>
            {cats.map((c) => <HBar key={c.id} label={c.label} value={Math.round((100 * c.count) / total)} />)}
          </div>
          <div className="grid k3">
            {cats.map((c) => {
              const g = GUIDE[c.id];
              const q = quality.find((x) => x.category === c.label);
              return (
                <div key={c.id} className="card stack" style={{ gap: 8 }}>
                  <div className="row">
                    <h2 style={{ margin: 0 }}>{c.label}</h2>
                    <span className="spacer" />
                    <Link href={`/inbox/`} className="pill accent" style={{ textDecoration: "none" }}>{c.count} message{c.count > 1 ? "s" : ""}</Link>
                  </div>
                  <div>{g?.description}</div>
                  <div className="muted small">Exemples : {g?.examples.map((e) => `« ${e} »`).join(" · ")}</div>
                  <div className="row small">
                    <span className="muted">Risque habituel : {g?.risk}</span>
                    <span className="spacer" />
                    {q && <span className="muted">Précision 30 j : {q.precision} % · {q.corrections} correction{q.corrections > 1 ? "s" : ""}</span>}
                  </div>
                </div>
              );
            })}
          </div>
          <div className="banner info">
            Une catégorie mal prédite se corrige dans l'écran <Link href="/reclassement/">Reclassement</Link> : chaque correction
            est enregistrée comme étiquette humaine et reprise par Evidently et par le prochain entraînement.
          </div>
        </div>
      )}
    </Shell>
  );
}
