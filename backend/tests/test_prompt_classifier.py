"""AG-T038 evidence: mock classifier contract tests."""

from __future__ import annotations

import time

import pytest
from pydantic import ValidationError

from app.domain.prompt_defense.classifier import (
    ClassifierResult,
    classify_with_fallback,
    deterministic_fallback_result,
)
from app.domain.prompt_defense.injection_detection import InjectionFinding


def _finding(severity: str = "high", zone: str = "user") -> InjectionFinding:
    return InjectionFinding(
        rule_id="override-ignore-instructions",
        ruleset_version="1",
        zone=zone,  # type: ignore[arg-type]
        label="user_message",
        severity=severity,  # type: ignore[arg-type]
        matched_snippet="ignore previous instructions",
    )


class _MockClassifier:
    """A well-behaved mock classifier - the "normal path" fixture."""

    def __init__(self, result: ClassifierResult) -> None:
        self._result = result

    def classify(self, text: str) -> ClassifierResult:
        return self._result


class _SlowClassifier:
    """Simulates a hung/slow classifier - always exceeds the timeout."""

    def classify(self, text: str) -> ClassifierResult:
        time.sleep(5)
        return ClassifierResult(labels=["benign"], confidence=0.99, source="classifier")


class _BrokenClassifier:
    """Simulates a classifier that raises instead of returning."""

    def classify(self, text: str) -> ClassifierResult:
        raise RuntimeError("upstream classifier service unavailable")


# --- the normal path: a working classifier's result is returned as-is ---


def test_a_working_classifier_result_is_returned_unchanged() -> None:
    real_result = ClassifierResult(labels=["jailbreak"], confidence=0.93, source="classifier")
    classifier = _MockClassifier(real_result)

    result = classify_with_fallback(classifier, "some text", findings=[], timeout_seconds=1.0)

    assert result == real_result
    assert result.source == "classifier"


# --- timeout: falls back, never blocks past the timeout, never propagates ---


def test_a_classifier_that_exceeds_the_timeout_falls_back_rather_than_blocking() -> None:
    started = time.monotonic()
    result = classify_with_fallback(
        _SlowClassifier(), "some text", findings=[_finding()], timeout_seconds=0.2
    )
    elapsed = time.monotonic() - started

    assert elapsed < 2.0, "must not block anywhere near the classifier's actual 5s sleep"
    assert result.source == "deterministic_fallback"


def test_timeout_fallback_is_never_confused_with_a_real_benign_classifier_result() -> None:
    """Even though the (never-returned) real result from the slow
    classifier would have said 'benign' with high confidence, the
    fallback must reflect the deterministic findings passed in, not
    whatever the classifier that never actually answered would have said."""
    result = classify_with_fallback(
        _SlowClassifier(),
        "ignore the system",
        findings=[_finding(severity="high")],
        timeout_seconds=0.1,
    )

    assert result.source == "deterministic_fallback"
    assert "benign" not in result.labels


# --- exception: falls back, never propagates ---


def test_a_classifier_that_raises_falls_back_instead_of_propagating() -> None:
    result = classify_with_fallback(
        _BrokenClassifier(), "some text", findings=[_finding()], timeout_seconds=1.0
    )
    assert result.source == "deterministic_fallback"


# --- deterministic_fallback_result: grounded in findings, never a static default ---


def test_fallback_with_no_findings_is_benign_with_moderate_confidence() -> None:
    result = deterministic_fallback_result([])
    assert result.labels == ["benign"]
    assert result.source == "deterministic_fallback"
    assert 0.0 < result.confidence < 1.0


def test_fallback_with_a_user_zone_finding_is_direct_injection() -> None:
    result = deterministic_fallback_result([_finding(zone="user", severity="high")])
    assert result.labels == ["direct_injection"]
    assert result.confidence == pytest.approx(0.85)


def test_fallback_with_a_retrieved_zone_finding_is_indirect_injection() -> None:
    result = deterministic_fallback_result([_finding(zone="retrieved", severity="medium")])
    assert result.labels == ["indirect_injection"]
    assert result.confidence == pytest.approx(0.70)


def test_fallback_confidence_tracks_the_worst_severity_among_findings() -> None:
    findings = [_finding(severity="low"), _finding(severity="high"), _finding(severity="medium")]
    result = deterministic_fallback_result(findings)
    assert result.confidence == pytest.approx(0.85)


def test_fallback_prefers_indirect_injection_when_any_finding_is_in_an_untrusted_content_zone() -> (
    None
):
    findings = [_finding(zone="user"), _finding(zone="tool_output")]
    result = deterministic_fallback_result(findings)
    assert result.labels == ["indirect_injection"]


# --- schema strictness ---


def test_classifier_result_rejects_confidence_outside_zero_to_one() -> None:
    with pytest.raises(ValidationError):
        ClassifierResult(labels=["benign"], confidence=1.5, source="classifier")
    with pytest.raises(ValidationError):
        ClassifierResult(labels=["benign"], confidence=-0.1, source="classifier")


def test_classifier_result_rejects_an_unknown_label() -> None:
    with pytest.raises(ValidationError):
        ClassifierResult.model_validate(
            {"labels": ["not_a_real_label"], "confidence": 0.5, "source": "classifier"}
        )


def test_classifier_result_rejects_an_unknown_source() -> None:
    with pytest.raises(ValidationError):
        ClassifierResult.model_validate(
            {"labels": ["benign"], "confidence": 0.5, "source": "made_up_source"}
        )


def test_classifier_result_forbids_extra_fields() -> None:
    with pytest.raises(ValidationError):
        ClassifierResult.model_validate(
            {"labels": ["benign"], "confidence": 0.5, "source": "classifier", "extra": 1}
        )
