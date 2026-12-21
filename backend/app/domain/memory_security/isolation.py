"""Cross-task / cross-organization memory isolation (AG-T064).

Organization isolation is already structural -
`app.repositories.base.OrganizationScopedRepository.get` returns `None` for
a row belonging to a different organization (AG-T005), so a compartment in
another organization is already unreachable before this module is ever
consulted. This module adds the one additional axis organization-scoping
does not cover: task partitioning *within* the same organization.
`short_term`/`long_term` compartments are scoped to the single task they
were created for; only `shared`-tier compartments are deliberately
readable across tasks in the same organization - that is what "shared
memory" (AG-T061's task wording) means."""

from __future__ import annotations

from app.domain.memory_security.enums import MemoryTier


def is_memory_access_authorized(
    *, tier: str, compartment_task_id: str, requesting_task_id: str
) -> bool:
    """Whether a caller working on `requesting_task_id` may access a
    compartment of the given `tier` created for `compartment_task_id`.
    Organization scoping is enforced separately, upstream, by the
    repository the compartment was already fetched through."""
    if tier == MemoryTier.SHARED.value:
        return True
    return compartment_task_id == requesting_task_id


__all__ = ["is_memory_access_authorized"]
