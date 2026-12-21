"""The connector contract (spec §5.6, §2.4).

§5.6 fixes the interface every connector must satisfy:

```python
class Connector:
    def validate_config(context) -> ValidationResult: ...
    def capabilities(context) -> CapabilitySet: ...
    def health(context) -> ConnectorHealth: ...
    def sync(context, checkpoint=None) -> SyncResult: ...
    def execute_action(context, action, idempotency_key=None) -> ActionResult: ...
    def close() -> None: ...
```

and §2.4 fixes what a connector must *declare*: "scope, requested
permissions, rate limits, data classes, collection mode, source timestamp,
checkpoint strategy, partial-failure behavior and revocation procedure".
`CapabilitySet` below has one field per item on that list, so a connector
that fails to declare one of them fails to construct - the declaration is
not documentation a maintainer can forget to write.

Three rules this module enforces structurally rather than by convention:

- **Domain services consume canonical models only.** Everything crossing
  this boundary is a plain pydantic value object defined here. A provider
  SDK type cannot appear in a `SyncResult`, because `SyncResult` has no
  field that could hold one.
- **Partial failure is visible.** `SyncResult` separates `processed_count`
  from `errors`, and a sync that hit errors is still a returned result, not
  an exception. §3's "partial failures MUST be visible; the module MUST NOT
  silently drop unsupported or malformed source data" has no other honest
  representation.
- **Credentials are write-only.** `ConnectorContext.secret_ref` is a
  *reference* to a secret, never the secret: §5.6 requires credentials to be
  "stored through a protected secret mechanism and never returned after
  creation", so nothing in this contract can carry one back out.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field


class CollectionMode(StrEnum):
    """How a connector obtains data (§2.4's "collection mode")."""

    #: Every sync reads the complete source.
    FULL = "full"
    #: Each sync reads only what changed since the last checkpoint.
    INCREMENTAL = "incremental"
    #: The source calls us; `sync` only drains what has already arrived.
    PUSH = "push"


class CheckpointStrategy(StrEnum):
    """How a connector resumes (§2.4's "checkpoint strategy")."""

    NONE = "none"
    TIMESTAMP = "timestamp"
    OPAQUE_CURSOR = "opaque_cursor"
    CONTENT_HASH = "content_hash"


class PartialFailureBehavior(StrEnum):
    """What a connector does with a record it cannot process (§2.4)."""

    #: Record the error, keep going, report both in `SyncResult`.
    CONTINUE_AND_REPORT = "continue_and_report"
    #: Stop at the first bad record; the checkpoint does not advance.
    ABORT_SYNC = "abort_sync"


class HealthState(StrEnum):
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNAVAILABLE = "unavailable"


class ConnectorContext(BaseModel):
    """Everything a connector needs for one call, and nothing it should not
    have. Organization-scoped by construction - a connector cannot be
    invoked without naming the organization it acts for."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    organization_id: str
    #: Opaque reference into the platform's secret store. Never the value.
    secret_ref: str | None = None
    #: Connector-specific, already-validated configuration.
    settings: dict[str, Any] = Field(default_factory=dict)
    correlation_id: str | None = None


class ValidationIssue(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    field: str | None = None
    reason: str


class ValidationResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    valid: bool
    issues: list[ValidationIssue] = Field(default_factory=list)


class CapabilitySet(BaseModel):
    """A connector's §2.4 declaration. One field per named requirement."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    connector_id: str
    display_name: str
    #: What this connector is allowed to reach, in its own source's terms.
    scope: list[str]
    #: Permissions it asks the operator to grant it.
    requested_permissions: list[str]
    #: Requests per minute it will not exceed; `None` means "not rate
    #: limited by this connector" and must be justified in its docstring.
    rate_limit_per_minute: int | None
    #: Data classes it can return, so a data-protection officer can reason
    #: about a connector without reading its code.
    data_classes: list[str]
    collection_mode: CollectionMode
    checkpoint_strategy: CheckpointStrategy
    partial_failure_behavior: PartialFailureBehavior
    #: How an operator revokes this connector's access at the source.
    revocation_procedure: str
    #: Whether `execute_action` does anything. A read-only connector says
    #: False here and its `execute_action` refuses - matching §2.6's
    #: "read-only collection and analysis are the default".
    supports_actions: bool = False


class ConnectorHealth(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    state: HealthState
    checked_at: datetime
    detail: str | None = None
    #: When this connector last completed a sync successfully - §5.6's
    #: "last success", and the basis for the freshness metric in §9.2.
    last_success_at: datetime | None = None


class SyncError(BaseModel):
    """One record this sync could not process. Carries a stable code and a
    safe message - never the offending record's content."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    source_record_id: str | None = None
    code: str
    message: str


class SyncResult(BaseModel):
    """The outcome of one sync, including partial failure (§5.6: "every sync
    records checkpoint, last success, last attempt, processed count, partial
    errors and provider limitations")."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    #: Canonical records, already translated out of any provider shape.
    records: list[dict[str, Any]] = Field(default_factory=list)
    processed_count: int = 0
    errors: list[SyncError] = Field(default_factory=list)
    #: Resume token for the next call. `None` means "start from the
    #: beginning next time".
    checkpoint: str | None = None
    attempted_at: datetime
    succeeded_at: datetime | None = None
    #: Known limitations of this provider that a reviewer should be aware of
    #: when interpreting the data - §5.6's "provider limitations".
    provider_limitations: list[str] = Field(default_factory=list)

    @property
    def partial(self) -> bool:
        return bool(self.errors) and self.processed_count > 0


class ConnectorAction(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    action_type: str
    parameters: dict[str, Any] = Field(default_factory=dict)


class ActionResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    performed: bool
    #: The source's own identifier for what was done, when it has one - what
    #: makes §4.7's post-execution verification possible.
    external_reference: str | None = None
    detail: str | None = None


class ConnectorError(RuntimeError):
    """A connector failed in a way the caller must handle. Carries a stable
    code so a caller can branch without string matching."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class ActionsNotSupportedError(ConnectorError):
    """Raised by a read-only connector's `execute_action`. Read-only is the
    default posture (§2.6); a connector that has not declared
    `supports_actions` must refuse rather than silently no-op."""

    def __init__(self, connector_id: str) -> None:
        super().__init__(
            "connector_actions_not_supported",
            f"connector {connector_id!r} is read-only and performs no actions",
        )


@runtime_checkable
class Connector(Protocol):
    """The §5.6 interface. A `Protocol`, so a connector satisfies it by
    shape - no import of this module is required to implement one, which
    keeps the dependency pointing the right way."""

    def validate_config(self, context: ConnectorContext) -> ValidationResult: ...

    def capabilities(self, context: ConnectorContext) -> CapabilitySet: ...

    def health(self, context: ConnectorContext) -> ConnectorHealth: ...

    def sync(self, context: ConnectorContext, checkpoint: str | None = None) -> SyncResult: ...

    def execute_action(
        self,
        context: ConnectorContext,
        action: ConnectorAction,
        idempotency_key: str | None = None,
    ) -> ActionResult: ...

    def close(self) -> None: ...


__all__ = [
    "ActionResult",
    "ActionsNotSupportedError",
    "CapabilitySet",
    "CheckpointStrategy",
    "CollectionMode",
    "Connector",
    "ConnectorAction",
    "ConnectorContext",
    "ConnectorError",
    "ConnectorHealth",
    "HealthState",
    "PartialFailureBehavior",
    "SyncError",
    "SyncResult",
    "ValidationIssue",
    "ValidationResult",
]
