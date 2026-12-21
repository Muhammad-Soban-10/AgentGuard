"""Organization-safe pagination, sorting and page envelopes (spec §5.4).

> "List endpoints support organization-safe pagination, filtering, sorting
> and stable cursor or page semantics."

Three pieces live here:

- **`PageParams`** - a FastAPI dependency carrying `limit`/`offset`/`sort`/
  `order`, with bounded limits so a caller cannot ask for an unbounded page.
- **`Page[T]`** - the response envelope. Returning a bare JSON array (what
  every list route used to do) leaves a client no way to learn the total
  count or whether more rows exist, and makes adding pagination later a
  breaking change.
- **`paginate()`** - applies params to an already-organization-scoped
  SQLAlchemy `Select`, and runs the matching `COUNT`.

**Stability.** Offset paging over an unstable sort silently skips or repeats
rows between pages. Every ordering built here therefore appends the primary
key as a final tiebreaker, so the total order is deterministic even when many
rows share a `created_at`.

**Sort-field safety.** `sort` names a column, so it is attacker-controlled
input reaching the query builder. It is resolved against the mapped model's
real attributes via SQLAlchemy's inspection API and rejected otherwise -
never interpolated into SQL text.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal, TypeVar

from fastapi import Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Select, func, inspect, select
from sqlalchemy.orm import Session

from app.core.errors import CODE_VALIDATION_ERROR, AgentGuardError, ErrorDetail

T = TypeVar("T")

DEFAULT_LIMIT = 50
MAX_LIMIT = 500

SortOrder = Literal["asc", "desc"]


class PageParams(BaseModel):
    """Query parameters shared by every list endpoint."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    limit: int = Field(default=DEFAULT_LIMIT, ge=1, le=MAX_LIMIT)
    offset: int = Field(default=0, ge=0)
    sort: str | None = None
    order: SortOrder = "desc"


def page_params(
    limit: Annotated[
        int,
        Query(ge=1, le=MAX_LIMIT, description="Maximum number of records to return."),
    ] = DEFAULT_LIMIT,
    offset: Annotated[int, Query(ge=0, description="Number of records to skip.")] = 0,
    sort: Annotated[
        str | None,
        Query(description="Column to sort by. Defaults to created_at."),
    ] = None,
    order: Annotated[SortOrder, Query(description="Sort direction.")] = "desc",
) -> PageParams:
    return PageParams(limit=limit, offset=offset, sort=sort, order=order)


PageParamsDep = Annotated[PageParams, Depends(page_params)]


class Page[ItemT](BaseModel):
    """A single page of results plus the counters a client needs to render
    pagination controls without a second request."""

    model_config = ConfigDict(extra="forbid")

    items: list[ItemT]
    total: int
    limit: int
    offset: int
    #: `offset` for the next page, or `None` when this is the last page - so
    #: a client can page forward without recomputing arithmetic.
    next_offset: int | None = None


def _resolve_sort_column(model: type[Any], sort: str | None) -> Any:
    mapper = inspect(model)
    default = getattr(model, "created_at", None) or mapper.primary_key[0]
    if sort is None:
        return default
    attribute = mapper.attrs.get(sort)
    if attribute is None or not hasattr(model, sort):
        allowed = sorted(attr.key for attr in mapper.column_attrs)
        raise AgentGuardError(
            CODE_VALIDATION_ERROR,
            "the requested sort column does not exist on this resource",
            status_code=422,
            details=[
                ErrorDetail(
                    field="sort",
                    reason=f"unknown column {sort!r}; expected one of: {', '.join(allowed)}",
                )
            ],
        )
    return getattr(model, sort)


def apply_ordering(statement: Select[Any], model: type[Any], params: PageParams) -> Select[Any]:
    """Order `statement` by the requested column, always tiebroken by the
    primary key so offset paging is stable (see module docstring)."""
    column = _resolve_sort_column(model, params.sort)
    primary_key = inspect(model).primary_key[0]
    if params.order == "asc":
        return statement.order_by(column.asc(), primary_key.asc())
    return statement.order_by(column.desc(), primary_key.desc())


def paginate(
    session: Session,
    statement: Select[Any],
    model: type[Any],
    params: PageParams,
) -> tuple[list[Any], int]:
    """Run `statement` as one page plus its total count.

    `statement` must already be organization-scoped by its caller (that is
    `OrganizationScope.query()`'s job); this function never adds or relaxes
    a scope filter, it only orders, slices and counts what it is given.
    """
    total = session.execute(
        select(func.count()).select_from(statement.order_by(None).subquery())
    ).scalar_one()
    ordered = apply_ordering(statement, model, params)
    rows = list(session.execute(ordered.limit(params.limit).offset(params.offset)).scalars().all())
    return rows, int(total)


def build_page[ItemT](rows: list[ItemT], total: int, params: PageParams) -> Page[ItemT]:
    """Wrap one already-materialised page of items in its envelope.

    Constructs the *unparametrized* `Page`: a PEP 695 type parameter has no
    runtime value inside the function body, so `Page[ItemT](...)` would ask
    pydantic to build a schema for an unbound TypeVar. Callers pass real
    response schemas (never ORM rows), so the declared return type is
    accurate and FastAPI's own `response_model` validates the concrete
    element type on the way out.
    """
    consumed = params.offset + len(rows)
    page: Page[ItemT] = Page(
        items=list(rows),
        total=total,
        limit=params.limit,
        offset=params.offset,
        next_offset=consumed if consumed < total else None,
    )
    return page


def paginate_sequence[ItemT](rows: list[ItemT], params: PageParams) -> Page[ItemT]:
    """Page an already-materialised list.

    Used by the few endpoints whose result set is computed in Python (a
    correlation pass, an in-memory assurance run) rather than queried, so
    they expose the same envelope as every database-backed list rather than
    a bare array.
    """
    window = rows[params.offset : params.offset + params.limit]
    return build_page(window, len(rows), params)


__all__ = [
    "DEFAULT_LIMIT",
    "MAX_LIMIT",
    "Page",
    "PageParams",
    "PageParamsDep",
    "apply_ordering",
    "build_page",
    "page_params",
    "paginate",
    "paginate_sequence",
]
