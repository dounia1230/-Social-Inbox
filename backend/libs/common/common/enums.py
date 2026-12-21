"""Fixed values shared by frontend and backend (Contrat d'API, section 01)."""

from enum import StrEnum


class Channel(StrEnum):
    EMAIL = "email"
    WHATSAPP = "whatsapp"
    TELEGRAM = "telegram"
    FACEBOOK = "facebook"


class Status(StrEnum):
    ANALYZING = "analyzing"
    DRAFT_READY = "draft_ready"
    TO_VALIDATE = "to_validate"
    APPROVED = "approved"
    SENT = "sent"
    REJECTED = "rejected"
    SPAM = "spam"
    FAILED = "failed"


class SpamVerdict(StrEnum):
    CLEAN = "clean"
    SUSPECT = "suspect"
    SPAM = "spam"
    PHISHING = "phishing"
    NEWSLETTER = "newsletter"


# Every verdict except "clean" keeps the message out of the inbox and
# out of the draft-service (rule: spam never gets a draft or a reply).
NOT_CLEAN = {SpamVerdict.SUSPECT, SpamVerdict.SPAM, SpamVerdict.PHISHING, SpamVerdict.NEWSLETTER}

# Category ids (no accents) and their display labels. Same 6 classes as M3.
CATEGORIES: dict[str, str] = {
    "support": "Support",
    "commande": "Commande",
    "facture": "Facture",
    "reclamation": "Réclamation",
    "vente": "Vente",
    "question": "Question",
}
