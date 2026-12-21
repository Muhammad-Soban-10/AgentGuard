"""Sandbox/dry-run execution preview (AG-T071; spec module 10, ADR-0001).

AgentGuard is a policy/gateway framework, not a tool runtime - there is no
real invocation path for it to sandbox. "Execute" here means: build a
structured, isolated *preview* of what an approval-eligible tool call would
do, without ever touching a real target. Isolation is a property of the two
supported modes themselves, not a permission check:

- `FIXTURE` mode never runs anything - it only accepts and redacts a
  caller-supplied canned response (the same shape a stubbed/sandboxed tool
  implementation would have returned), so whatever "execution" happened,
  happened entirely outside this system.
- `SAFE_PREVIEW` mode fabricates nothing at all: it echoes back only fields
  AgentGuard already recorded about the request itself (target, argument
  digest, risk summary) when the `ApprovalRequest` was created (AG-T070).

Either way, a sandbox preview never mints an `ExecutionToken` (AG-T059) and
never resolves the `ApprovalRequest` - it is purely informational for
whoever is about to decide, the same "predicates/builders stay pure, one
service function does the I/O" split `output_validation.effect_verification`
(AG-T069) already established.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from app.domain.approval.enums import SandboxExecutionMode
from app.domain.output_validation.dlp_scan import redact_leaks, scan_output_for_leaks

SANDBOX_PREVIEW_VERSION = "1"


class SandboxPreviewNotEligibleError(ValueError):
    """Raised when `FIXTURE` mode is requested with no fixture output
    supplied, or `SAFE_PREVIEW` mode is requested with one - the same
    "reject at the boundary, never silently substitute" shape
    `TokenNotEligibleError` (AG-T059) and `ApprovalNotEligibleError`
    (AG-T070) already established."""


class SandboxPreviewResult(BaseModel):
    """One sandbox/dry-run preview (AG-T071). `isolated` is always `True` -
    it is not a flag a caller can set, only a witness that this result was
    produced by one of the two isolated code paths above and carries no
    live side effect."""

    model_config = ConfigDict(extra="forbid")

    mode: SandboxExecutionMode
    preview_version: str
    isolated: bool
    output_preview: dict[str, object]
    output_digest: str | None
    dlp_findings_redacted: int


def build_sandbox_preview(
    *,
    mode: SandboxExecutionMode,
    target: str,
    arguments_digest: str,
    risk_summary: dict[str, object],
    fixture_output: dict[str, object] | None = None,
) -> SandboxPreviewResult:
    """Build one isolated preview. `fixture_output` must be supplied for
    `FIXTURE` mode and must be omitted for `SAFE_PREVIEW` mode - each mode
    accepts exactly the inputs its isolation guarantee depends on, nothing
    more."""
    if mode == SandboxExecutionMode.FIXTURE:
        if fixture_output is None:
            raise SandboxPreviewNotEligibleError(
                "fixture mode requires fixture_output; none was supplied"
            )
        # Defense in depth: even a canned fixture response is run through
        # the same DLP scanner real tool output goes through (AG-T067) -
        # a fixture author's mistake (pasting a real-looking secret into a
        # test fixture) should never surface unredacted here.
        serialized = _stringify(fixture_output)
        scan = scan_output_for_leaks(serialized)
        redacted_text = redact_leaks(serialized)
        return SandboxPreviewResult(
            mode=mode,
            preview_version=SANDBOX_PREVIEW_VERSION,
            isolated=True,
            output_preview={"fixture_output": redacted_text},
            output_digest=None,
            dlp_findings_redacted=len(scan.findings),
        )

    if fixture_output is not None:
        raise SandboxPreviewNotEligibleError("safe_preview mode does not accept fixture_output")
    return SandboxPreviewResult(
        mode=mode,
        preview_version=SANDBOX_PREVIEW_VERSION,
        isolated=True,
        output_preview={
            "target": target,
            "arguments_digest": arguments_digest,
            "risk_summary": risk_summary,
        },
        output_digest=arguments_digest,
        dlp_findings_redacted=0,
    )


def _stringify(value: dict[str, object]) -> str:
    return "\n".join(f"{key}: {item}" for key, item in sorted(value.items(), key=str))


__all__ = [
    "SANDBOX_PREVIEW_VERSION",
    "SandboxPreviewNotEligibleError",
    "SandboxPreviewResult",
    "build_sandbox_preview",
]
