"""AG-T054 evidence: risk-tag validation tests.

`ToolRiskProfile` carries a tool's target class, the data classes it can
touch, whether its effect is reversible, and its baseline obligations -
risk metadata kept separate from `ToolRegistryEntry` itself (see
`models.py`'s module docstring). Covers persistence/round-trip, the
`target_class` enum validator's defense-in-depth backstop, and
organization isolation (the same guarantee every other repository test in
this codebase already covers).
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy.orm import Session

from app.core.identifiers import IdentifierError
from app.core.org_scope import OrganizationContext, OrganizationScope
from app.domain.registry.enums import DataClass
from app.domain.tool_authorization.enums import Obligation, TargetClass
from app.domain.tool_authorization.models import ToolRiskProfile
from app.services.tool_authorization_service import create_risk_profile, get_risk_profile_for_tool


def _scope(org_id: uuid.UUID | None = None) -> OrganizationScope:
    return OrganizationScope(OrganizationContext(organization_id=org_id or uuid.uuid4()))


def test_create_risk_profile_round_trips_every_field(sqlite_session: Session) -> None:
    scope = _scope()
    tool_id = uuid.uuid4()

    profile = create_risk_profile(
        sqlite_session,
        scope,
        tool_registry_entry_id=tool_id,
        target_class=TargetClass.FINANCIAL,
        data_classes_accessed=[DataClass.CONFIDENTIAL.value],
        reversible=False,
        default_obligations=[Obligation.NOTIFY_OWNER.value],
    )

    assert profile.tool_registry_entry_id == tool_id
    assert profile.target_class == TargetClass.FINANCIAL.value
    assert profile.data_classes_accessed == [DataClass.CONFIDENTIAL.value]
    assert profile.reversible is False
    assert profile.default_obligations == [Obligation.NOTIFY_OWNER.value]


def test_get_risk_profile_for_tool_returns_none_when_unprofiled(sqlite_session: Session) -> None:
    scope = _scope()
    assert get_risk_profile_for_tool(sqlite_session, scope, uuid.uuid4()) is None


def test_get_risk_profile_for_tool_is_organization_isolated(sqlite_session: Session) -> None:
    owner_scope = _scope()
    other_scope = _scope()
    tool_id = uuid.uuid4()
    create_risk_profile(
        sqlite_session,
        owner_scope,
        tool_registry_entry_id=tool_id,
        target_class=TargetClass.DATABASE,
        data_classes_accessed=[],
        reversible=True,
        default_obligations=[],
    )

    assert get_risk_profile_for_tool(sqlite_session, other_scope, tool_id) is None
    assert get_risk_profile_for_tool(sqlite_session, owner_scope, tool_id) is not None


def test_invalid_target_class_is_rejected_by_the_model_validator(sqlite_session: Session) -> None:
    with pytest.raises(IdentifierError):
        ToolRiskProfile(
            tool_registry_entry_id=uuid.uuid4(),
            target_class="not_a_real_target_class",
            data_classes_accessed=[],
            reversible=True,
            default_obligations=[],
        )
