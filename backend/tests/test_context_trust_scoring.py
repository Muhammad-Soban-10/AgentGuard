"""AG-T044 evidence: reason-code tests.

Every assertion here checks not just the resulting risk level but the
specific reason codes that produced it - "explainable" is the actual
requirement, not just "produces a number."
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.domain.prompt_defense.injection_detection import InjectionFinding
from app.domain.rag_ingestion.trust_scoring import (
    TRUST_SCORING_POLICY_VERSION,
    ContextTrustScore,
    score_context_trust,
)
from app.domain.registry.enums import TrustState

_NOW = datetime(2026, 9, 9, tzinfo=UTC)


def _finding(severity: str = "high") -> InjectionFinding:
    return InjectionFinding(
        rule_id="override-ignore-instructions",
        ruleset_version="1",
        zone="retrieved",
        label="retrieved:0",
        severity=severity,  # type: ignore[arg-type]
        matched_snippet="ignore previous instructions",
    )


def _score(
    *,
    trust_state: TrustState = TrustState.TRUSTED,
    has_signature: bool = True,
    age_days: int = 0,
    findings: list[InjectionFinding] | None = None,
) -> ContextTrustScore:
    return score_context_trust(
        source_trust_state=trust_state,
        has_signature=has_signature,
        ingested_at=_NOW - timedelta(days=age_days),
        now=_NOW,
        injection_findings=findings or [],
    )


# --- the best possible case: everything clean ---


def test_a_trusted_signed_fresh_clean_source_is_low_risk_with_only_the_baseline_reason_code() -> (
    None
):
    result = _score(trust_state=TrustState.TRUSTED, has_signature=True, age_days=0, findings=[])

    assert result.risk_level == "low"
    assert result.points == 0
    assert result.reason_codes == ["source_trust:trusted"]
    assert result.policy_version == TRUST_SCORING_POLICY_VERSION


# --- source trust reason codes ---


@pytest.mark.parametrize(
    ("trust_state", "expected_points", "expected_code"),
    [
        (TrustState.TRUSTED, 0, "source_trust:trusted"),
        (TrustState.PROVISIONAL, 2, "source_trust:provisional"),
        (TrustState.UNTRUSTED, 4, "source_trust:untrusted"),
        (TrustState.RESTRICTED, 6, "source_trust:restricted"),
        (TrustState.REVOKED, 10, "source_trust:revoked"),
    ],
)
def test_source_trust_state_contributes_its_own_points_and_reason_code(
    trust_state: TrustState, expected_points: int, expected_code: str
) -> None:
    result = _score(trust_state=trust_state, has_signature=True, age_days=0)

    assert result.points == expected_points
    assert result.reason_codes == [expected_code]


def test_a_revoked_source_is_always_high_risk_regardless_of_other_clean_signals() -> None:
    result = _score(trust_state=TrustState.REVOKED, has_signature=True, age_days=0, findings=[])
    assert result.risk_level == "high"


# --- provenance/signature reason code ---


def test_an_unsigned_document_adds_the_unsigned_reason_code_and_points() -> None:
    signed = _score(has_signature=True)
    unsigned = _score(has_signature=False)

    assert "provenance:unsigned" not in signed.reason_codes
    assert "provenance:unsigned" in unsigned.reason_codes
    assert unsigned.points == signed.points + 2


# --- freshness reason codes ---


@pytest.mark.parametrize(
    ("age_days", "expected_code"),
    [
        (3, None),
        (10, "freshness:aging_over_7_days"),
        (45, "freshness:stale_over_30_days"),
        (120, "freshness:very_stale_over_90_days"),
    ],
)
def test_freshness_reason_code_tracks_content_age(age_days: int, expected_code: str | None) -> None:
    result = _score(age_days=age_days)

    freshness_codes = [code for code in result.reason_codes if code.startswith("freshness:")]
    if expected_code is None:
        assert freshness_codes == []
    else:
        assert freshness_codes == [expected_code]


def test_very_stale_content_never_also_carries_the_less_severe_freshness_code() -> None:
    """The freshness table's thresholds are mutually exclusive - very
    stale content gets exactly one freshness reason code, not a stack of
    every threshold it happens to also exceed."""
    result = _score(age_days=200)
    freshness_codes = [code for code in result.reason_codes if code.startswith("freshness:")]
    assert freshness_codes == ["freshness:very_stale_over_90_days"]


# --- injection indicator reason codes ---


def test_no_injection_findings_adds_no_injection_reason_code() -> None:
    result = _score(findings=[])
    assert not any(code.startswith("injection:") for code in result.reason_codes)


@pytest.mark.parametrize(
    ("severity", "expected_code"),
    [
        ("low", "injection:low_severity_finding"),
        ("medium", "injection:medium_severity_finding"),
        ("high", "injection:high_severity_finding"),
    ],
)
def test_injection_finding_severity_drives_its_own_reason_code(
    severity: str, expected_code: str
) -> None:
    result = _score(findings=[_finding(severity=severity)])
    assert expected_code in result.reason_codes


def test_worst_severity_among_multiple_findings_is_what_is_reported() -> None:
    result = _score(
        findings=[_finding(severity="low"), _finding(severity="high"), _finding(severity="medium")]
    )
    injection_codes = [code for code in result.reason_codes if code.startswith("injection:")]
    assert injection_codes == ["injection:high_severity_finding"]


# --- combined risk-level thresholds ---


def test_multiple_moderate_signals_combine_into_medium_risk_not_low() -> None:
    result = _score(
        trust_state=TrustState.PROVISIONAL,  # 2
        has_signature=False,  # +2
        age_days=10,  # +1
        findings=[],
    )
    assert result.points == 5
    assert result.risk_level == "medium"


def test_a_high_severity_injection_finding_on_an_untrusted_unsigned_stale_source_is_high_risk() -> (
    None
):
    result = _score(
        trust_state=TrustState.UNTRUSTED,  # 4
        has_signature=False,  # +2
        age_days=120,  # +5
        findings=[_finding(severity="high")],  # +8
    )
    assert result.points == 19
    assert result.risk_level == "high"
    assert result.reason_codes == [
        "source_trust:untrusted",
        "provenance:unsigned",
        "freshness:very_stale_over_90_days",
        "injection:high_severity_finding",
    ]


# --- schema strictness ---


def test_context_trust_score_forbids_extra_fields() -> None:
    with pytest.raises(ValidationError):
        ContextTrustScore.model_validate(
            {
                "risk_level": "low",
                "points": 0,
                "policy_version": "1",
                "reason_codes": [],
                "extra": 1,
            }
        )


def test_context_trust_score_rejects_an_unknown_risk_level() -> None:
    with pytest.raises(ValidationError):
        ContextTrustScore.model_validate(
            {
                "risk_level": "catastrophic",
                "points": 0,
                "policy_version": "1",
                "reason_codes": [],
            }
        )


def test_context_trust_score_rejects_negative_points() -> None:
    with pytest.raises(ValidationError):
        ContextTrustScore.model_validate(
            {
                "risk_level": "low",
                "points": -1,
                "policy_version": "1",
                "reason_codes": [],
            }
        )
