"""AG-T020 evidence: generic JSON/CSV registry import - normalization,
partial-failure reporting, and retry/deduplication (re-importing the same
row updates the existing entity instead of duplicating it)."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy.orm import Session

from app.core.org_scope import OrganizationContext, OrganizationScope
from app.repositories.registry_repository import AISystemRepository
from app.services import registry_import_service

ORG = uuid.uuid4()


def _scope() -> OrganizationScope:
    return OrganizationScope(OrganizationContext(ORG))


def test_json_import_creates_new_entities(sqlite_session: Session) -> None:
    scope = _scope()
    records = registry_import_service.parse_json_records(
        """
        [
            {
                "external_id": "sys-1",
                "source_namespace": "fixture",
                "name": "Support Copilot",
                "purpose": "Answer tickets",
                "environment": "production",
                "owner": "team-a@example.test"
            },
            {
                "external_id": "sys-2",
                "source_namespace": "fixture",
                "name": "Sales Copilot",
                "purpose": "Draft proposals",
                "environment": "staging",
                "owner": "team-b@example.test"
            }
        ]
        """
    )

    result = registry_import_service.import_records(
        sqlite_session, scope, entity_type="ai_system", records=records
    )
    sqlite_session.commit()

    assert len(result.created) == 2
    assert result.updated == []
    assert result.failed == []
    assert {s.name for s in AISystemRepository(sqlite_session, scope).list_all()} == {
        "Support Copilot",
        "Sales Copilot",
    }


def test_csv_import_creates_new_entities(sqlite_session: Session) -> None:
    scope = _scope()
    csv_text = (
        "external_id,source_namespace,name,purpose,environment,owner\n"
        "sys-1,fixture,Support Copilot,Answer tickets,production,team-a@example.test\n"
    )
    records = registry_import_service.parse_csv_records(csv_text)

    result = registry_import_service.import_records(
        sqlite_session, scope, entity_type="ai_system", records=records
    )
    sqlite_session.commit()

    assert len(result.created) == 1
    entities = AISystemRepository(sqlite_session, scope).list_all()
    assert entities[0].name == "Support Copilot"
    assert entities[0].source_record_id == "fixture:sys-1"


def test_reimporting_the_same_row_updates_instead_of_duplicating(sqlite_session: Session) -> None:
    """The "retry" / "deduplication" evidence: importing the same
    (source_namespace, external_id) pair twice must never create two rows,
    and the second import should apply any changed fields."""
    scope = _scope()
    first_records = registry_import_service.parse_json_records(
        """
        [{"external_id": "sys-1", "source_namespace": "fixture", "name": "Support Copilot",
          "purpose": "Answer tickets", "environment": "production", "owner": "team-a@example.test"}]
        """
    )
    first_result = registry_import_service.import_records(
        sqlite_session, scope, entity_type="ai_system", records=first_records
    )
    sqlite_session.commit()
    assert len(first_result.created) == 1

    # Re-run with the same external_id/source_namespace but a changed owner.
    second_records = registry_import_service.parse_json_records(
        """
        [{"external_id": "sys-1", "source_namespace": "fixture", "name": "Support Copilot",
          "purpose": "Answer tickets", "environment": "production", "owner": "team-c@example.test"}]
        """
    )
    second_result = registry_import_service.import_records(
        sqlite_session, scope, entity_type="ai_system", records=second_records
    )
    sqlite_session.commit()

    assert second_result.created == []
    assert len(second_result.updated) == 1
    assert second_result.updated[0] == first_result.created[0]

    entities = AISystemRepository(sqlite_session, scope).list_all()
    assert len(entities) == 1
    assert entities[0].owner == "team-c@example.test"


def test_a_malformed_row_is_reported_without_aborting_the_batch(sqlite_session: Session) -> None:
    scope = _scope()

    def _row(eid: str, name: str, purpose: str, environment: str, owner: str) -> dict[str, object]:
        return {
            "external_id": eid,
            "source_namespace": "fixture",
            "name": name,
            "purpose": purpose,
            "environment": environment,
            "owner": owner,
        }

    records: list[dict[str, object]] = [
        _row("sys-1", "Support Copilot", "Answer tickets", "production", "team-a@example.test"),
        _row("sys-2", "Bad System", "p", "not-a-real-environment", "team-a@example.test"),
        _row("sys-3", "Sales Copilot", "Draft proposals", "staging", "team-b@example.test"),
    ]

    result = registry_import_service.import_records(
        sqlite_session, scope, entity_type="ai_system", records=records
    )
    sqlite_session.commit()

    assert len(result.created) == 2
    assert len(result.failed) == 1
    assert result.failed[0].row_index == 1

    entities = {s.name for s in AISystemRepository(sqlite_session, scope).list_all()}
    assert entities == {"Support Copilot", "Sales Copilot"}


def test_a_row_missing_external_id_is_reported_as_a_failure(sqlite_session: Session) -> None:
    scope = _scope()
    records = registry_import_service.parse_json_records(
        """
        [{"source_namespace": "fixture", "name": "No External Id", "purpose": "p",
          "environment": "production", "owner": "a@example.test"}]
        """
    )

    result = registry_import_service.import_records(
        sqlite_session, scope, entity_type="ai_system", records=records
    )
    sqlite_session.commit()

    assert result.created == []
    assert len(result.failed) == 1
    assert "external_id" in result.failed[0].error


def test_import_rejects_an_unknown_entity_type(sqlite_session: Session) -> None:
    scope = _scope()
    with pytest.raises(registry_import_service.RegistryImportError):
        registry_import_service.import_records(
            sqlite_session, scope, entity_type="not_a_real_entity", records=[]
        )
