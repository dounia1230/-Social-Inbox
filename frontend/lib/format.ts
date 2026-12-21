// Display labels (Contrat d'API, section 01) and small formatting helpers.
import type { Channel, RiskLevel, Role, SpamVerdict, Status } from "./api";

export const RISK: Record<RiskLevel, string> = { low: "Faible", medium: "Moyen", high: "Élevé", critical: "Critique" };
export const RISK_LEVELS: RiskLevel[] = ["low", "medium", "high", "critical"];
export const STATUS: Record<Status, string> = {
  analyzing: "Analyse en cours", draft_ready: "Brouillon prêt", to_validate: "À valider", approved: "Approuvé",
  sent: "Envoyé", rejected: "Rejeté", spam: "Spam", failed: "Échec d'envoi",
};
export const CHANNEL: Record<Channel, string> = {
  email: "Email", telegram: "Telegram", whatsapp: "WhatsApp", facebook: "Messenger",
};
export const VERDICT: Record<SpamVerdict, string> = {
  clean: "Légitime", suspect: "Suspect", spam: "Spam", phishing: "Phishing", newsletter: "Newsletter",
};
export const ROLE: Record<Role, string> = { admin: "Administrateur", agent: "Agent" };
export const CATEGORY_IDS = ["support", "commande", "facture", "reclamation", "vente", "question"] as const;
export const CATEGORY_LABEL: Record<string, string> = {
  support: "Support", commande: "Commande", facture: "Facture",
  reclamation: "Réclamation", vente: "Vente", question: "Question",
};

export function ago(iso: string | null | undefined): string {
  if (!iso) return "—";
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return "à l'instant";
  if (s < 3600) return `il y a ${Math.floor(s / 60)} min`;
  if (s < 86400) return `il y a ${Math.floor(s / 3600)} h`;
  return new Date(iso).toLocaleDateString("fr-FR", { day: "numeric", month: "short" });
}

export function minutes(m: number | null | undefined): string {
  if (m == null) return "—";
  if (m < 60) return `${Math.round(m)} min`;
  if (m < 1440) return `${Math.round((m / 60) * 10) / 10} h`;
  return `${Math.round(m / 1440)} j`;
}

export const pct = (v: number | null | undefined) => (v == null ? "—" : `${v} %`);

export const dateTime = (iso: string | null) =>
  iso ? new Date(iso).toLocaleString("fr-FR", { dateStyle: "short", timeStyle: "short" }) : "—";
