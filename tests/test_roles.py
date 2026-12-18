"""Business rule: who may validate which risk level (cahier des charges, section 03)."""

import pytest
from common.roles import RiskLevel, Role, can_validate


@pytest.mark.parametrize("level", ["low", "medium", "high"])
def test_agent_validates_low_to_high(level):
    assert can_validate(Role.AGENT, level) is True


def test_agent_cannot_validate_critical():
    assert can_validate(Role.AGENT, RiskLevel.CRITICAL) is False


@pytest.mark.parametrize("level", list(RiskLevel))
def test_admin_validates_every_level(level):
    assert can_validate(Role.ADMIN, level) is True


def test_unknown_role_or_level_is_rejected():
    with pytest.raises(ValueError):
        can_validate("superuser", "low")
    with pytest.raises(ValueError):
        can_validate("agent", "urgent")
