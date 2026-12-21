"""Organization-scoping helper and context resolution (AG-T005 / ADR-0004).

Every Postgres query, Redis key, and object-storage path for organization-owned
data must be constructed through `OrganizationScope` rather than ad hoc, so a
developer cannot accidentally write an unscoped access. Real cross-service
isolation coverage against a live Postgres/Redis/MinIO lands in AG-T009; the
tests alongside this module verify the construction and validation logic
itself (positive and negative), independent of which backend is running.

Three entry points populate the process with an `OrganizationContext`:
requests, background jobs, and ingested events. All three funnel through the
same validation (`resolve_context_from_headers`) so isolation guarantees are
uniform. `resolve_context_from_headers` is deliberately named after its current
*interim* source (an HTTP header / plain string) — AG-T006 replaces the caller
in `app/api/deps.py` with a validated OIDC token's organization claim; this
module's contract (`OrganizationContext` in, `OrganizationScopeError` on
anything invalid) does not change when that happens.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any, TypeVar, cast

from sqlalchemy import Select, select

from app.core.db import Base

ModelT = TypeVar("ModelT", bound=Base)


class OrganizationScopeError(ValueError):
    """Raised when organization-scoped data is accessed, constructed, or
    resolved without a valid organization_id."""


@dataclass(frozen=True, slots=True)
class OrganizationContext:
    """The resolved organization (and optionally workspace) for one request,
    job, or event. `workspace_id` is optional — not every operation is
    workspace-scoped — but `organization_id` is always required."""

    organization_id: uuid.UUID
    workspace_id: uuid.UUID | None = None


class OrganizationScope:
    """Constructs organization-scoped queries, new-row stamps, cache keys, and
    object-storage paths from a resolved `OrganizationContext`."""

    def __init__(self, context: OrganizationContext) -> None:
        self.context = context

    @property
    def organization_id(self) -> uuid.UUID:
        return self.context.organization_id

    def query(self, model: type[ModelT]) -> Select[tuple[ModelT]]:
        """Build a SELECT for `model` filtered to this scope's organization_id.

        `model` must be an organization-owned entity (i.e. it must define an
        `organization_id` column, normally via `CommonEntityMixin`). Repository
        methods must go through this instead of calling `select(model)`
        directly, so an unscoped query cannot happen by accident.
        """
        if not hasattr(model, "organization_id"):
            raise OrganizationScopeError(
                f"{model.__name__} has no organization_id column; it is not an "
                "organization-owned entity and must not be queried through OrganizationScope"
            )
        # ModelT is only bound to Base (not every Base subclass has organization_id);
        # the hasattr check above is the real guarantee, this cast just reflects it
        # to the type checker.
        return select(model).where(cast(Any, model).organization_id == self.context.organization_id)

    def stamp(self, instance: ModelT) -> ModelT:
        """Set `organization_id` on a new instance from this scope, overriding
        any value the caller may already have set. The scope — not the caller —
        is always the source of truth for which organization owns a new row."""
        if not hasattr(instance, "organization_id"):
            raise OrganizationScopeError(
                f"{type(instance).__name__} has no organization_id column; it is "
                "not an organization-owned entity"
            )
        instance.organization_id = self.context.organization_id
        return instance

    def cache_key(self, *parts: str) -> str:
        """Build an organization-prefixed Redis key."""
        if not parts:
            raise OrganizationScopeError("cache_key requires at least one part")
        return ":".join(["org", str(self.context.organization_id), *parts])

    def object_path(self, *parts: str) -> str:
        """Build an organization-prefixed object-storage path."""
        if not parts:
            raise OrganizationScopeError("object_path requires at least one part")
        return "/".join([str(self.context.organization_id), *parts])


def _parse_uuid(value: str, field_name: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except ValueError as exc:
        raise OrganizationScopeError(f"{field_name} is not a valid UUID: {value!r}") from exc


def resolve_context_from_headers(
    organization_id: str | None, workspace_id: str | None = None
) -> OrganizationContext:
    """Interim request-context resolution: trusts a caller-supplied
    organization_id/workspace_id string pair. Used directly today (see
    `app/api/deps.py`) and reused by the job/event resolvers below so all three
    entry points share one validation path."""
    if not organization_id:
        raise OrganizationScopeError(
            "organization_id is required to resolve an OrganizationContext"
        )
    org_uuid = _parse_uuid(organization_id, "organization_id")
    ws_uuid = _parse_uuid(workspace_id, "workspace_id") if workspace_id else None
    return OrganizationContext(organization_id=org_uuid, workspace_id=ws_uuid)


def resolve_context_from_job_kwargs(job_kwargs: dict[str, object]) -> OrganizationContext:
    """Resolve context for a background job. Every job function must accept
    `organization_id` (and optionally `workspace_id`) as an explicit keyword
    argument, enqueued by the caller's own `OrganizationScope` — jobs never
    infer their organization from ambient state."""
    organization_id = job_kwargs.get("organization_id")
    workspace_id = job_kwargs.get("workspace_id")
    if not isinstance(organization_id, str):
        raise OrganizationScopeError("job is missing a string organization_id keyword argument")
    return resolve_context_from_headers(
        organization_id, workspace_id if isinstance(workspace_id, str) else None
    )


def resolve_context_from_event(event: dict[str, object]) -> OrganizationContext:
    """Resolve context for an ingested event/webhook payload. Event envelopes
    must carry `organization_id`; this is validated the same way as
    request/job context so isolation guarantees are uniform across all three
    entry points."""
    organization_id = event.get("organization_id")
    workspace_id = event.get("workspace_id")
    if not isinstance(organization_id, str):
        raise OrganizationScopeError("event envelope is missing a string organization_id field")
    return resolve_context_from_headers(
        organization_id, workspace_id if isinstance(workspace_id, str) else None
    )
