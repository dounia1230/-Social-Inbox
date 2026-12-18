"""Roles, risk levels and the validation-rights rule.

This rule is a business decision from the cahier des charges (section 03):
- an agent validates low, medium and high messages;
- only an admin validates critical messages.

It lives here, in plain Python, so the workflow-service (approve endpoint) and
the api-gateway (`permissions.canApprove`, `/team`) use exactly the same rule.
The server always re-checks it: the frontend button state is only a hint.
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


# Order used to compare levels: risk = max(...) and "risk never lowers itself".
RISK_ORDER: dict[RiskLevel, int] = {
    RiskLevel.LOW: 0,
    RiskLevel.MEDIUM: 1,
    RiskLevel.HIGH: 2,
    RiskLevel.CRITICAL: 3,
}

# Highest level each role may approve.
MAX_LEVEL_BY_ROLE: dict[Role, RiskLevel] = {
    Role.AGENT: RiskLevel.HIGH,
    Role.ADMIN: RiskLevel.CRITICAL,
}


def can_validate(role: Role | str, level: RiskLevel | str) -> bool:
    """True if a user with `role` may approve a draft whose final risk is `level`."""
    role = Role(role)
    level = RiskLevel(level)
    return RISK_ORDER[level] <= RISK_ORDER[MAX_LEVEL_BY_ROLE[role]]
