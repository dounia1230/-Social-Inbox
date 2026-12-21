"""Simple rule-based models ("modèles de référence").

They serve two purposes:
- ml/train.py compares each trained model to its baseline (a model that can't
  beat simple rules is not worth promoting);
- the ml-inference-service falls back on them when no model bundle has been
  promoted yet, so the pipeline works from day one.
"""

from common.enums import CATEGORIES
from common.risk_rules import DEFAULT_RULES, apply_rules, normalize

SPAM_WORDS = [
    "gagnez",
    "gagne",
    "winner",
    "prize",
    "lottery",
    "loterie",
    "bitcoin",
    "crypto",
    "viagra",
    "casino",
    "free money",
    "argent facile",
    "cliquez ici",
    "click here",
    "offre exclusive",
    "100% gratuit",
]
PHISHING_WORDS = [
    "mot de passe",
    "password",
    "verify your account",
    "vérifiez votre compte",
    "compte suspendu",
    "account suspended",
    "bit.ly",
    "confirm your identity",
    "confirmez votre identité",
    "carte bancaire",
    "code pin",
]
NEWSLETTER_WORDS = ["unsubscribe", "se désabonner", "désinscrire", "newsletter", "no-reply", "noreply"]

CATEGORY_WORDS = {
    "facture": ["facture", "invoice", "paiement", "payment", "tva", "reçu", "receipt"],
    "reclamation": [
        "endommag",
        "cassé",
        "damaged",
        "broken",
        "rembours",
        "refund",
        "plainte",
        "complain",
        "inacceptable",
        "déçu",
        "retard",
    ],
    "commande": ["commande", "order", "livraison", "delivery", "colis", "suivi", "tracking"],
    "vente": ["devis", "quote", "tarif", "price", "prix", "acheter", "buy", "remise", "discount"],
    "support": [
        "bug",
        "erreur",
        "error",
        "connexion",
        "login",
        "mot de passe oublié",
        "application",
        "ne fonctionne",
        "doesn't work",
        "not working",
    ],
}


def _has(text: str, words: list[str]) -> bool:
    norm = normalize(text)
    return any(normalize(w) in norm for w in words)


def spam_baseline(text: str) -> str:
    """'ham' | 'spam' | 'phishing'"""
    if _has(text, PHISHING_WORDS):
        return "phishing"
    if _has(text, SPAM_WORDS):
        return "spam"
    return "ham"


def is_newsletter(text: str) -> bool:
    return _has(text, NEWSLETTER_WORDS)


def importance_baseline(text: str) -> str:
    """Hard rules alone; 'medium' for money topics, else 'low'."""
    level, _ = apply_rules(text, DEFAULT_RULES)
    if level:
        return level.value
    if _has(text, CATEGORY_WORDS["facture"] + CATEGORY_WORDS["commande"]):
        return "medium"
    return "low"


def category_baseline(text: str) -> str:
    for cat, words in CATEGORY_WORDS.items():
        if _has(text, words):
            return cat
    return "question"


assert set(CATEGORY_WORDS) | {"question"} == set(CATEGORIES)
