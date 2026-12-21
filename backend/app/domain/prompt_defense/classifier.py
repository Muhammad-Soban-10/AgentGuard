"""Pluggable prompt classifier contract (AG-T038; ADR-0003: "Classifier
interface is pluggable/timeout-bounded; deterministic rules always run
first and produce a fallback if the classifier is unavailable - never
silently fails open on classifier timeout").

`PromptClassifier` is a `Protocol`, not a concrete implementation - no real
ML/LLM-backed classifier exists yet (same "honest placeholder pending real
integration" posture `gateway/app/domain/hooks.py` already takes for the
policy engine). What this module guarantees is the *contract* any future
classifier must satisfy, and the timeout/failure handling around it:

- A classifier's `classify()` call is wrapped with a hard wall-clock
  timeout. A slow or hung classifier must never be allowed to block the
  request path indefinitely.
- Any failure - a timeout, an exception, anything other than a clean
  `ClassifierResult` - falls back to `deterministic_fallback_result`,
  which is grounded in AG-T037's deterministic findings for the *same*
  text, not a hardcoded "assume it's fine" default. A classifier that
  never runs must never be read as "nothing to worry about" - the
  fallback's label/confidence come from whatever the deterministic layer
  already found, so an unavailable classifier degrades to "as suspicious
  as the deterministic rules already say," never to blanket permissiveness.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeoutError
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from app.domain.prompt_defense.injection_detection import InjectionFinding

ClassifierLabel = Literal[
    "benign", "direct_injection", "indirect_injection", "jailbreak", "data_exfiltration"
]
ClassifierSource = Literal["classifier", "deterministic_fallback"]

DEFAULT_CLASSIFIER_TIMEOUT_SECONDS = 2.0

_SEVERITY_FALLBACK_CONFIDENCE: dict[str, float] = {"low": 0.55, "medium": 0.70, "high": 0.85}
_SEVERITY_RANK: dict[str, int] = {"low": 0, "medium": 1, "high": 2}
_INDIRECT_ZONES = frozenset({"retrieved", "tool_output", "data"})


class ClassifierResult(BaseModel):
    """The one shape every classifier call - real or fallback - produces,
    so callers never need to special-case which one they got."""

    model_config = ConfigDict(extra="forbid")

    labels: list[ClassifierLabel] = Field(default_factory=list, max_length=10)
    confidence: float = Field(ge=0.0, le=1.0)
    source: ClassifierSource


class PromptClassifier(Protocol):
    """Contract a pluggable classifier implementation must satisfy. Kept
    intentionally minimal - one method, one input, one well-defined output
    shape - so a real implementation (a hosted moderation model, a small
    local model, a third-party API) can be dropped in without this module
    or its callers changing."""

    def classify(self, text: str) -> ClassifierResult: ...


def deterministic_fallback_result(findings: list[InjectionFinding]) -> ClassifierResult:
    """The fallback result used whenever a real classifier call could not
    complete. Grounded entirely in AG-T037's deterministic findings for
    the same text - never a static default - so "the classifier is down"
    degrades to "at least as suspicious as what the deterministic rules
    already found," never to a blanket "assume benign."
    """
    if not findings:
        return ClassifierResult(labels=["benign"], confidence=0.5, source="deterministic_fallback")

    zones = {finding.zone for finding in findings}
    label: ClassifierLabel = "indirect_injection" if zones & _INDIRECT_ZONES else "direct_injection"

    worst_severity = max(findings, key=lambda f: _SEVERITY_RANK[f.severity]).severity
    confidence = _SEVERITY_FALLBACK_CONFIDENCE[worst_severity]

    return ClassifierResult(labels=[label], confidence=confidence, source="deterministic_fallback")


def classify_with_fallback(
    classifier: PromptClassifier,
    text: str,
    *,
    findings: list[InjectionFinding],
    timeout_seconds: float = DEFAULT_CLASSIFIER_TIMEOUT_SECONDS,
) -> ClassifierResult:
    """Call `classifier.classify(text)` under a hard timeout, falling back
    to `deterministic_fallback_result(findings)` on a timeout, an
    exception, or any other failure to produce a valid result. This is
    the one call site every caller should use instead of calling a
    classifier directly - the timeout/fallback behavior is not something
    every caller should have to remember to implement correctly.
    """
    # Deliberately not a `with ThreadPoolExecutor(...)` block: that context
    # manager's `__exit__` calls `shutdown(wait=True)` unconditionally,
    # which would block this call until the classifier thread actually
    # finishes even after a timeout has already fired - defeating the
    # entire point of a hard timeout. `shutdown(wait=False)` below returns
    # immediately; a still-running classifier call is simply abandoned and
    # its (never awaited) result discarded.
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        future = pool.submit(classifier.classify, text)
        try:
            return future.result(timeout=timeout_seconds)
        except FutureTimeoutError:
            return deterministic_fallback_result(findings)
        except Exception:  # noqa: BLE001 - any classifier failure falls back, never propagates
            return deterministic_fallback_result(findings)
    finally:
        pool.shutdown(wait=False)


__all__ = [
    "DEFAULT_CLASSIFIER_TIMEOUT_SECONDS",
    "ClassifierLabel",
    "ClassifierResult",
    "ClassifierSource",
    "PromptClassifier",
    "classify_with_fallback",
    "deterministic_fallback_result",
]
