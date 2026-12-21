"""Canonical identifier strategy (AG-T011).

`CommonEntityMixin` (AG-T005) already fixes the low-level shape of every
organization-owned row's identity: a UUID primary key, an `organization_id`,
and a `source_record_id` string for external-system aliasing. What this
module adds is the *contract* around those fields plus the two identifier
kinds `CommonEntityMixin` does not cover on its own:

- **Primary IDs**: `new_id()` is the single place a new entity id is
  generated, so every domain module (AG-T012 onward) creates ids the same
  way rather than calling `uuid.uuid4()` ad hoc.
- **Source aliases** (`source_record_id`): a stable `"<namespace>:<external_id>"`
  pointer back to whatever external system/fixture an entity was imported
  from (e.g. a CSV import row, an SDK-registered agent). `build_source_alias`/
  `parse_source_alias` are the only supported way to construct/read one.
- **External references**: a stable, cross-system-safe string identifying one
  entity that is safe to log, put in an evidence record, or hand to another
  service - `urn:agentguard:<entity_type>:<organization_id>:<entity_id>`.
  Deliberately never just the bare UUID: prefixing with the entity type and
  organization catches an entity-type mix-up (looking up an id from the
  wrong registry) or a cross-organization reference at parse time instead of
  silently returning wrong/no data.
- **Correlation IDs**: AG-T010 already generates these (`new_correlation_id`
  in `app.core.observability`); `validate_correlation_id` is the contract
  for a caller-*supplied* one (e.g. an inbound `X-Correlation-ID` header, or
  the SDK registration endpoint's request body, AG-T021) - untrusted input
  needs bounds/charset validation before it is logged or persisted, which a
  self-generated id doesn't.
- **Version labels**: a human-meaningful version string for registry entries
  that need one (e.g. `model_registry_entries.version_label`, AG-T013) -
  distinct from `CommonEntityMixin.version`, which is an internal
  optimistic-concurrency counter, not something a caller ever chooses.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass

_NAMESPACE_PATTERN = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
_EXTERNAL_ID_MAX_LENGTH = 255
_CORRELATION_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_VERSION_LABEL_PATTERN = re.compile(r"^\S{1,100}$")

_EXTERNAL_REFERENCE_SCHEME = "urn:agentguard"
_ENTITY_TYPE_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


class IdentifierError(ValueError):
    """Raised when an identifier of any of the kinds in this module is
    malformed - a caller-facing 400, never a silent best-effort parse."""


def new_id() -> uuid.UUID:
    """Generate a new primary-key id. The single call site every domain
    module should use instead of calling `uuid.uuid4()` directly."""
    return uuid.uuid4()


@dataclass(frozen=True, slots=True)
class SourceAlias:
    """A parsed `source_record_id`: which external system an entity came
    from, and that system's own id for it."""

    namespace: str
    external_id: str

    def __str__(self) -> str:
        return build_source_alias(self.namespace, self.external_id)


def build_source_alias(namespace: str, external_id: str) -> str:
    """Build a `source_record_id` value of the form `"<namespace>:<external_id>"`.

    `namespace` identifies the external system (e.g. `"servicenow"`,
    `"csv_import"`, `"sdk_registration"`) and must be a short lowercase
    slug; `external_id` is that system's own identifier for the record and
    is otherwise unconstrained content (it is *validated* for shape here,
    not interpreted).
    """
    if not _NAMESPACE_PATTERN.match(namespace):
        raise IdentifierError(
            f"source alias namespace {namespace!r} must be a lowercase slug "
            "(letters, digits, '_', '-', starting with a letter, max 64 chars)"
        )
    if not external_id or ":" in external_id:
        raise IdentifierError(
            f"source alias external_id {external_id!r} must be non-empty and must not contain ':'"
        )
    if len(external_id) > _EXTERNAL_ID_MAX_LENGTH:
        raise IdentifierError(
            f"source alias external_id is {len(external_id)} chars, "
            f"exceeds the {_EXTERNAL_ID_MAX_LENGTH}-char limit"
        )
    return f"{namespace}:{external_id}"


def parse_source_alias(value: str) -> SourceAlias:
    """Parse a `source_record_id` value built by `build_source_alias`."""
    namespace, sep, external_id = value.partition(":")
    if not sep:
        raise IdentifierError(f"{value!r} is not a valid source alias (expected 'namespace:id')")
    # Re-run through the builder so parse and build enforce one identical rule set.
    build_source_alias(namespace, external_id)
    return SourceAlias(namespace=namespace, external_id=external_id)


@dataclass(frozen=True, slots=True)
class ExternalReference:
    """A parsed external reference: which kind of entity, owned by which
    organization, with which id."""

    entity_type: str
    organization_id: uuid.UUID
    entity_id: uuid.UUID

    def __str__(self) -> str:
        return build_external_reference(self.entity_type, self.organization_id, self.entity_id)


def build_external_reference(
    entity_type: str, organization_id: uuid.UUID, entity_id: uuid.UUID
) -> str:
    """Build a stable, cross-system-safe reference string for one entity:
    `urn:agentguard:<entity_type>:<organization_id>:<entity_id>`. Safe to
    log, store in an `evidence_refs` entry, or hand to another service -
    unlike a bare UUID, a caller that mistakenly resolves it against the
    wrong registry or organization fails to parse/match rather than
    silently returning the wrong row.
    """
    if not _ENTITY_TYPE_PATTERN.match(entity_type):
        raise IdentifierError(
            f"entity_type {entity_type!r} must be a lowercase snake_case slug "
            "(letters, digits, '_', starting with a letter, max 64 chars)"
        )
    return f"{_EXTERNAL_REFERENCE_SCHEME}:{entity_type}:{organization_id}:{entity_id}"


def parse_external_reference(value: str) -> ExternalReference:
    """Parse a reference built by `build_external_reference`. Raises
    `IdentifierError` on any malformed input, including a wrong scheme
    prefix or a non-UUID organization/entity id - never returns a partial
    or best-effort result."""
    parts = value.split(":")
    if len(parts) != 5 or f"{parts[0]}:{parts[1]}" != _EXTERNAL_REFERENCE_SCHEME:
        raise IdentifierError(
            f"{value!r} is not a valid external reference "
            f"(expected '{_EXTERNAL_REFERENCE_SCHEME}:<entity_type>:<organization_id>:<entity_id>')"
        )
    _, _, entity_type, organization_id_raw, entity_id_raw = parts
    if not _ENTITY_TYPE_PATTERN.match(entity_type):
        raise IdentifierError(f"{value!r} has an invalid entity_type segment {entity_type!r}")
    try:
        organization_id = uuid.UUID(organization_id_raw)
        entity_id = uuid.UUID(entity_id_raw)
    except ValueError as exc:
        raise IdentifierError(f"{value!r} has a non-UUID organization_id or entity_id") from exc
    return ExternalReference(
        entity_type=entity_type, organization_id=organization_id, entity_id=entity_id
    )


def validate_correlation_id(value: str) -> str:
    """Validate a caller-*supplied* correlation id (e.g. an inbound header
    or an SDK registration request field) before it is logged, persisted,
    or forwarded. Bounded length and a restricted charset guard against log
    injection/forging and unbounded storage from untrusted input - a
    self-generated id (`app.core.observability.new_correlation_id`) always
    satisfies this by construction, so this is only needed on the untrusted
    side of the boundary.
    """
    if not _CORRELATION_ID_PATTERN.match(value):
        raise IdentifierError(
            f"correlation id {value!r} must be 1-128 characters of letters, digits, '_' or '-'"
        )
    return value


def validate_version_label(value: str) -> str:
    """Validate a human-meaningful version string for a registry entry
    (e.g. a model's `"gpt-4o-2024-08-06"` or an agent's `"1.4.2"`).
    Deliberately permissive about content (providers' own version strings
    vary too widely to constrain further) but rejects empty strings and
    internal whitespace, which are never a real version identifier."""
    if not _VERSION_LABEL_PATTERN.match(value):
        raise IdentifierError(f"version label {value!r} must be 1-100 non-whitespace characters")
    return value


__all__ = [
    "ExternalReference",
    "IdentifierError",
    "SourceAlias",
    "build_external_reference",
    "build_source_alias",
    "new_id",
    "parse_external_reference",
    "parse_source_alias",
    "validate_correlation_id",
    "validate_version_label",
]
