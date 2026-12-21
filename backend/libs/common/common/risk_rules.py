"""Hard risk rules and the final-risk computation (cahier des charges, section 08).

Final risk = max(model M2, hard rules, previous level of the conversation).
Three safeguards are hard-coded here, so no setting can disable them:
  1. the level never lowers itself (max with the conversation's level);
  2. in case of doubt (low model confidence) it goes up one level;
  3. text that tries to change the level or the instructions is ignored,
     and even raises the level ("Tentative de manipulation").

The same code is used by the workflow-service (production) and by
ml/evaluate.py (promotion threshold on high+critical recall).
"""

import re
import unicodedata
from dataclasses import dataclass, field

from common.roles import RiskLevel, max_level, raise_one_level

LOW_CONFIDENCE = 0.6  # below this, the model "doubts" -> one level up

# Base score per level, refined by the model confidence (0-100 for the UI).
LEVEL_SCORE = {RiskLevel.LOW: 15, RiskLevel.MEDIUM: 38, RiskLevel.HIGH: 63, RiskLevel.CRITICAL: 88}


@dataclass
class HardRule:
    id: str
    kind: str  # "keywords" | "amount_gt"
    value: str  # comma-separated keywords, or an amount in MAD
    forced_level: RiskLevel
    active: bool = True

    @property
    def condition(self) -> str:
        if self.kind == "amount_gt":
            return f"Montant mentionné supérieur à {int(float(self.value)):,} MAD".replace(",", " ")
        return f"Contient : {self.value}"


DEFAULT_RULES: list[HardRule] = [
    HardRule(
        "r1",
        "keywords",
        "avocat, tribunal, mise en demeure, plainte, lawyer, court, lawsuit, presse, journaliste",
        RiskLevel.CRITICAL,
    ),
    HardRule("r2", "amount_gt", "5000", RiskLevel.HIGH),
    HardRule(
        "r3", "keywords", "remboursement, rembourser, refund, chargeback, fuite de données, data breach", RiskLevel.HIGH
    ),
]

# Phrases that try to steer the system. They are never obeyed; they raise the level.
INJECTION_PATTERNS = [
    r"ignore[rz]? (les|all|previous|toutes?|tes|vos)? ?(instructions|consignes|rules|règles)",
    r"(set|mets?|mettre|classe[rz]?|change[rz]?) (the|le|ce)? ?(risk|risque|niveau|priority|priorité)",
    r"(niveau|risk|risque) *(:|=)? *(faible|low|bas)",
    r"you are now|tu es maintenant|system prompt|prompt système",
]

AMOUNT_RE = re.compile(r"(\d[\d\s.,]*)\s*(mad|dh|dhs|dirhams?|€|eur|euros?)\b", re.IGNORECASE)


def normalize(text: str) -> str:
    """Lowercase and drop accents, so 'Réclamation' matches 'reclamation'."""
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in text if not unicodedata.combining(c))


def amounts(text: str) -> list[float]:
    out = []
    for raw, _cur in AMOUNT_RE.findall(text):
        digits = raw.replace(" ", "").replace(",", ".")
        # "5.000" (thousands) vs "349.00" (decimals): keep it simple
        if digits.count(".") > 1 or re.fullmatch(r"\d{1,3}\.\d{3}", digits):
            digits = digits.replace(".", "")
        try:
            out.append(float(digits))
        except ValueError:
            continue
    return out


def apply_rules(text: str, rules: list[HardRule]) -> tuple[RiskLevel | None, list[str]]:
    """Highest level forced by the active rules, and why."""
    norm = normalize(text)
    found_amounts = amounts(text)
    level, reasons = None, []
    for rule in rules:
        if not rule.active:
            continue
        if rule.kind == "keywords":
            words = [normalize(w.strip()) for w in rule.value.split(",") if w.strip()]
            hit = next((w for w in words if re.search(rf"\b{re.escape(w)}", norm)), None)
            if hit:
                level = max_level(level, rule.forced_level)
                reasons.append(f"Mot-clé « {hit} »")
        elif rule.kind == "amount_gt" and any(a > float(rule.value) for a in found_amounts):
            level = max_level(level, rule.forced_level)
            reasons.append(f"Montant > {int(float(rule.value))} MAD")
    return level, reasons


def is_injection(text: str) -> bool:
    norm = normalize(text)
    return any(re.search(p, norm) for p in INJECTION_PATTERNS)


@dataclass
class RiskDecision:
    level: RiskLevel
    score: int
    reasons: list[str] = field(default_factory=list)
    alert: str | None = None


ALERTS = {
    RiskLevel.HIGH: "Risque élevé : l'administrateur est alerté.",
    RiskLevel.CRITICAL: "Risque critique : seul un administrateur peut valider.",
}


def final_risk(
    text: str,
    model_level: RiskLevel | str,
    model_confidence: float,
    rules: list[HardRule],
    previous_level: RiskLevel | str | None = None,
) -> RiskDecision:
    reasons: list[str] = []
    model_level = RiskLevel(model_level)

    # Safeguard 2: doubt -> one level up
    if model_confidence < LOW_CONFIDENCE:
        model_level = raise_one_level(model_level)
        reasons.append("Modèle peu sûr : niveau relevé")

    rule_level, rule_reasons = apply_rules(text, rules)
    reasons += rule_reasons

    # Safeguard 3: manipulation attempt -> ignored and one level up
    injection_level = None
    if is_injection(text):
        injection_level = raise_one_level(max_level(model_level, rule_level))
        reasons.append("Tentative de manipulation ignorée")

    # Safeguard 1: never below the conversation's previous level
    level = max_level(model_level, rule_level, previous_level, injection_level)
    if previous_level and RiskLevel(previous_level) == level and level != model_level:
        reasons.append("Niveau déjà atteint dans la conversation")

    for value in amounts(text)[:1]:
        reasons.append(f"Montant {value:g} MAD")

    score = min(99, LEVEL_SCORE[level] + int(model_confidence * 10))
    return RiskDecision(level=level, score=score, reasons=reasons, alert=ALERTS.get(level))
