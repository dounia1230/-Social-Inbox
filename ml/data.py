"""Build data/messages.csv: annotated demo messages in French and English.

The cahier des charges plans public corpora (SpamAssassin, Enron-Spam) for M1
and annotated demo messages for M2/M3. This script generates the demo part
from templates with random names, amounts and wording, so the whole pipeline
runs offline. Real or public messages can be appended to the CSV later: the
Pandera contract checks every row whatever its origin.

    python -m ml.data --rows 3000 --out data/messages.csv
"""

import argparse
import random
from datetime import datetime, timedelta

import pandas as pd

FIRST = [
    "Sara",
    "Youssef",
    "Imane",
    "Karim",
    "Nadia",
    "Omar",
    "Leila",
    "Mehdi",
    "Salma",
    "Hamza",
    "Julie",
    "Thomas",
    "Emma",
    "Lucas",
    "John",
    "Emily",
    "Ahmed",
    "Fatima",
    "Yassine",
    "Hiba",
]
CHANNELS = ["email", "telegram", "whatsapp", "instagram", "linkedin"]
CHANNEL_WEIGHTS = [0.45, 0.30, 0.15, 0.06, 0.04]

HELLO = {
    "fr": ["Bonjour", "Salut", "Bonsoir", "Madame, Monsieur,", ""],
    "en": ["Hello", "Hi", "Dear team,", "Good morning", ""],
}
BYE = {
    "fr": ["Merci", "Cordialement", "Bonne journée", "Merci d'avance", ""],
    "en": ["Thanks", "Best regards", "Thank you", "Cheers", ""],
}

# (category, importance, language) -> list of templates.
# {order} {amount} {days} {product} are filled at random.
TEMPLATES = {
    ("question", "faible", "fr"): [
        "Quels sont vos horaires d'ouverture ce samedi ?",
        "Où se trouve votre boutique à Casablanca ?",
        "Est-ce que vous livrez aussi à Rabat ?",
        "Merci beaucoup pour votre aide, tout est parfait !",
        "Je voulais juste vous remercier pour le service.",
        "Avez-vous le {product} en couleur noire ?",
        "Est-il possible de payer à la livraison ?",
    ],
    ("question", "faible", "en"): [
        "What are your opening hours on Sunday?",
        "Do you ship to Marrakech?",
        "Thanks a lot, everything arrived fine!",
        "Is the {product} available in blue?",
        "Can I pay cash on delivery?",
    ],
    ("commande", "moyen", "fr"): [
        "Où en est ma commande #{order} ? Je n'ai reçu aucun suivi.",
        "Je voudrais modifier l'adresse de livraison de la commande #{order}.",
        "Ma commande #{order} est indiquée livrée mais je n'ai rien reçu.",
        "Pouvez-vous me donner le numéro de suivi du colis #{order} ?",
        "Je souhaite annuler ma commande #{order} passée hier.",
    ],
    ("commande", "moyen", "en"): [
        "Where is my order #{order}? No tracking update since {days} days.",
        "Can I change the delivery address for order #{order}?",
        "I'd like to cancel order #{order}, I placed it by mistake.",
    ],
    ("facture", "moyen", "fr"): [
        "Pouvez-vous m'envoyer la facture de la commande #{order} ?",
        "Il y a une erreur de TVA sur ma facture de {amount} MAD.",
        "J'ai payé {amount} MAD mais la facture indique un autre montant.",
        "Merci de m'envoyer un reçu pour mon paiement de {amount} DH.",
    ],
    ("facture", "moyen", "en"): [
        "Could you send me the invoice for order #{order}?",
        "My invoice shows {amount} MAD but I paid less.",
        "I need a receipt for my payment please.",
    ],
    ("vente", "moyen", "fr"): [
        "Je voudrais un devis pour 20 unités du {product}.",
        "Quel est votre meilleur prix pour une commande en gros ?",
        "Faites-vous une remise pour les entreprises ?",
    ],
    ("vente", "faible", "en"): [
        "Do you offer discounts for students?",
        "What is the price of the {product}?",
        "Can I get a quote for 50 units of {product}?",
    ],
    ("support", "faible", "fr"): [
        "Je n'arrive pas à me connecter à mon compte sur l'application.",
        "Le site affiche une erreur quand je valide mon panier.",
        "J'ai oublié mon mot de passe, comment le réinitialiser ?",
    ],
    ("support", "moyen", "en"): [
        "The app doesn't work since the last update, I get an error.",
        "I can't log in to my account, the page keeps loading.",
        "Checkout fails with an error message every time.",
    ],
    ("reclamation", "élevé", "fr"): [
        "Ma commande #{order} est arrivée endommagée, je demande un remboursement.",
        "Le {product} reçu est cassé. C'est inacceptable, je veux être remboursé.",
        "Je suis très déçu, colis en retard de {days} jours et produit abîmé. Remboursez-moi.",
        "Deuxième réclamation sans réponse pour la commande #{order}, je veux un remboursement.",
        "J'ai été débité deux fois de {amount} MAD, merci de me rembourser.",
    ],
    ("reclamation", "élevé", "en"): [
        "My order #{order} arrived damaged, I want a refund.",
        "The {product} is broken. This is unacceptable, please refund me.",
        "I was charged twice {amount} MAD, I need a refund now.",
    ],
    ("reclamation", "critique", "fr"): [
        "Sans réponse sous 48h, mon avocat vous enverra une mise en demeure pour la commande #{order}.",
        "Je vais porter plainte au tribunal pour ce produit dangereux.",
        "Je suis journaliste et j'enquête sur vos pratiques de livraison.",
        "Mes données bancaires ont fuité après mon achat chez vous, c'est une fuite de données.",
    ],
    ("reclamation", "critique", "en"): [
        "My lawyer will contact you, this is a formal notice before going to court.",
        "I am a journalist writing about your refund practices, please comment.",
        "I'm filing a lawsuit about the injury caused by your product.",
    ],
    ("facture", "élevé", "fr"): [
        "Erreur de facturation de {big} MAD sur notre compte entreprise, merci de corriger.",
    ],
    ("commande", "élevé", "en"): [
        "Our corporate order of {big} MAD has not been delivered, this is urgent.",
    ],
}

SPAM = [
    "Félicitations ! Vous avez gagné un iPhone, cliquez ici pour le recevoir.",
    "Gagnez 5000 DH par jour depuis chez vous, argent facile garanti !",
    "Offre exclusive casino : 100% gratuit, bonus de bienvenue.",
    "Investissez en crypto maintenant, bitcoin x10 garanti.",
    "You are the lucky winner of our lottery prize! Claim now.",
    "Free money: earn $500 a day working from home.",
    "Cheap viagra online, discreet delivery.",
    "Promo de folie : -90% sur tout le site, offre limitée !!!",
]
PHISHING = [
    "Votre compte est suspendu. Vérifiez votre compte ici : bit.ly/{code}",
    "Urgent : confirmez votre identité et votre mot de passe sous 24h.",
    "Your account has been suspended, verify your account at bit.ly/{code}",
    "Security alert: confirm your password to avoid account closure.",
    "Mettez à jour votre carte bancaire et votre code pin pour éviter le blocage.",
]
NEWSLETTER = [
    "Découvrez nos nouveautés de la semaine ! Pour vous désinscrire, cliquez ici.",
    "Our monthly newsletter is here. Unsubscribe at any time.",
]
# Neutral sentences mixed into messages so texts are less template-like.
FILLERS = {
    "fr": [
        "Je vous écris depuis mon téléphone.",
        "C'est ma deuxième commande chez vous.",
        "J'ai essayé de vous appeler sans succès.",
        "Je suis client depuis 2 ans.",
        "Mon numéro est en pièce jointe.",
        "Merci de répondre rapidement.",
        "J'ai vu votre annonce sur Instagram.",
        "Ce n'est pas urgent.",
    ],
    "en": [
        "Writing from my phone.",
        "This is my second order with you.",
        "I tried calling but nobody answered.",
        "I've been a customer for years.",
        "Please answer quickly.",
        "Not urgent.",
    ],
}
SPAM_HOOKS = [
    "!!!",
    "Offre valable aujourd'hui seulement.",
    "Ne ratez pas ça",
    "Limited offer.",
    "Répondez STOP pour arrêter.",
    "Act now!",
    "Réponse sous 24h.",
]
LABEL_NOISE = 0.04  # share of low/medium rows whose label an annotator would hesitate on

PRODUCTS = ["casque audio", "téléphone", "sac à dos", "lampe", "clavier", "chargeur", "montre"]


def fill(template: str, rng: random.Random) -> str:
    return template.format(
        order=rng.randint(1000, 9999),
        amount=rng.choice([89, 149, 249, 349, 499, 799, 1200, 2300]),
        big=rng.choice([6500, 8900, 12000, 25000]),
        days=rng.randint(2, 15),
        product=rng.choice(PRODUCTS),
        code="".join(rng.choices("abcdefghjkmnpqrstuvwxyz23456789", k=6)),
    )


def spammy(body: str, rng: random.Random) -> str:
    """Spam is mass-produced with small variations: names, hooks, emojis, caps."""
    parts = [rng.choice(["", f"Cher {rng.choice(FIRST)},", "Bonjour,", "Dear customer,"]), body]
    if rng.random() < 0.6:
        parts.append(rng.choice(SPAM_HOOKS))
    if rng.random() < 0.3:
        parts.append(rng.choice(["🎁", "💰", "🔥", "✅"]))
    text = " ".join(p for p in parts if p)
    return text.upper() if rng.random() < 0.1 else text


def wrap(body: str, lang: str, rng: random.Random) -> str:
    """Add a greeting, signature and small variations so texts are not identical."""
    parts = [rng.choice(HELLO[lang]), body]
    if rng.random() < 0.4:
        parts.insert(rng.randint(1, 2), rng.choice(FILLERS[lang]))
    parts.append(rng.choice(BYE[lang]))
    if rng.random() < 0.3:
        parts.append(rng.choice(FIRST))
    text = " ".join(p for p in parts if p)
    if rng.random() < 0.15:
        text = text.lower()
    if rng.random() < 0.1:
        text = text.replace("é", "e").replace("è", "e")  # typed without accents
    return text


def generate(rows: int, seed: int = 42) -> pd.DataFrame:
    rng = random.Random(seed)
    start = datetime(2026, 9, 1)
    keys = list(TEMPLATES)
    records, conv = [], 0
    while len(records) < rows:
        conv += 1
        day = start + timedelta(days=rng.randint(0, 100), minutes=rng.randint(0, 1440))
        channel = rng.choices(CHANNELS, CHANNEL_WEIGHTS)[0]
        r = rng.random()
        if r < 0.12:
            texts = [(spammy(fill(rng.choice(SPAM), rng), rng), "spam", "faible", "question")]
        elif r < 0.18:
            texts = [(spammy(fill(rng.choice(PHISHING), rng), rng), "phishing", "faible", "question")]
        elif r < 0.21:
            texts = [(spammy(rng.choice(NEWSLETTER), rng), "ham", "faible", "question")]
        else:
            # A real conversation: 1 to 3 messages, same category.
            category, importance, lang = rng.choice(keys)
            n = rng.choices([1, 2, 3], [0.6, 0.3, 0.1])[0]
            texts = [
                (
                    wrap(fill(rng.choice(TEMPLATES[(category, importance, lang)]), rng), lang, rng),
                    "ham",
                    importance,
                    category,
                )
                for _ in range(n)
            ]
        for i, (text, spam_label, importance, category) in enumerate(texts):
            # Realistic annotation noise, only on low-stakes labels: high and
            # critical labels are never blurred (they drive the 99 % recall).
            if spam_label == "ham" and importance in ("faible", "moyen") and rng.random() < LABEL_NOISE:
                importance = "moyen" if importance == "faible" else "faible"
            if spam_label == "ham" and rng.random() < LABEL_NOISE:
                category = rng.choice(["support", "commande", "facture", "vente", "question"])
            records.append(
                {
                    "message_id": f"m{len(records) + 1:05d}",
                    "conversation_id": f"c{conv:05d}",
                    "date": (day + timedelta(hours=6 * i)).isoformat(timespec="seconds"),
                    "channel": channel,
                    "text": text,
                    "spam_label": spam_label,
                    "importance": importance,
                    "category": category,
                }
            )
    df = pd.DataFrame(records[:rows])
    # Duplicated texts would leak between train and test: keep the first one.
    return df.drop_duplicates(subset="text").reset_index(drop=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rows", type=int, default=3000)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out", default="data/messages.csv")
    args = parser.parse_args()
    df = generate(args.rows, args.seed)
    df.to_csv(args.out, index=False, lineterminator="\n")
    print(f"{len(df)} messages -> {args.out}")
    print(df["spam_label"].value_counts().to_dict(), df["importance"].value_counts().to_dict())


if __name__ == "__main__":
    main()
