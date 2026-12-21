"""Roles, risk levels and the two core business rules.

1. Validation rights (cahier des charges, section 03):
   an agent validates low, medium and high; only an admin validates critical.
2. Final risk (section 08): max(model M2, hard rules, previous conversation
   level). The level never lowers itself, and in case of doubt it goes up.

These rules live here, in plain Python, so every service uses the same code.
The server always re-checks them: the frontend button state is only a hint.
"""

from enum import StrEnum


class Role(StrEnum):
    ADMIN = "admin"
    AGENT = "agent"


class RiskLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


RISK_ORDER: dict[RiskLevel, int] = {
    RiskLevel.LOW: 0,
    RiskLevel.MEDIUM: 1,
    RiskLevel.HIGH: 2,
    RiskLevel.CRITICAL: 3,
}
LEVELS_BY_ORDER = sorted(RISK_ORDER, key=RISK_ORDER.get)

# Highest level each role may approve.
MAX_LEVEL_BY_ROLE: dict[Role, RiskLevel] = {
    Role.AGENT: RiskLevel.HIGH,
    Role.ADMIN: RiskLevel.CRITICAL,
}

# Display text for the "Équipe" table and GET /validation-rules
CAN_VALIDATE_LABEL: dict[Role, str] = {
    Role.AGENT: "Faible à élevé",
    Role.ADMIN: "Tous les niveaux",
}


def can_validate(role: Role | str, level: RiskLevel | str) -> bool:
    """True if a user with `role` may approve a draft whose final risk is `level`."""
    role = Role(role)
    level = RiskLevel(level)
    return RISK_ORDER[level] <= RISK_ORDER[MAX_LEVEL_BY_ROLE[role]]


def max_level(*levels: RiskLevel | str | None) -> RiskLevel:
    """Highest of the given levels (None values are ignored)."""
    known = [RiskLevel(lv) for lv in levels if lv is not None]
    if not known:
        return RiskLevel.LOW
    return max(known, key=RISK_ORDER.get)


def raise_one_level(level: RiskLevel | str) -> RiskLevel:
    """Go up one level, capped at critical ("monter d'un niveau en cas de doute")."""
    idx = RISK_ORDER[RiskLevel(level)]
    return LEVELS_BY_ORDER[min(idx + 1, len(LEVELS_BY_ORDER) - 1)]
