"""Small text helpers shared by the services."""

import re

_EN = r"\b(the|my|is|and|you|please|order|refund|thanks|hello|your|have)\b"
_FR = r"\b(le|la|ma|mon|est|et|vous|merci|bonjour|commande|je|une)\b"


def detect_language(text: str) -> str:
    """'fr' or 'en', by counting frequent words. Enough for a FR/EN inbox."""
    low = text.lower()
    return "en" if len(re.findall(_EN, low)) > len(re.findall(_FR, low)) else "fr"
