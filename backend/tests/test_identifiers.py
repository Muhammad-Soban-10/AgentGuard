"""AG-T011 evidence: identifier contract tests.

Covers every identifier kind `app.core.identifiers` defines: primary ids,
source aliases, external references, correlation ids, and version labels -
both the accepted shapes and the rejected ones, since the contract is as
much about what must be refused as what is allowed.
"""

from __future__ import annotations

import uuid

import pytest

from app.core.identifiers import (
    ExternalReference,
    IdentifierError,
    SourceAlias,
    build_external_reference,
    build_source_alias,
    new_id,
    parse_external_reference,
    parse_source_alias,
    validate_correlation_id,
    validate_version_label,
)


def test_new_id_returns_distinct_uuids() -> None:
    first = new_id()
    second = new_id()
    assert isinstance(first, uuid.UUID)
    assert first != second


class TestSourceAlias:
    def test_build_then_parse_round_trips(self) -> None:
        alias = build_source_alias("csv_import", "ROW-42")
        assert alias == "csv_import:ROW-42"
        parsed = parse_source_alias(alias)
        assert parsed == SourceAlias(namespace="csv_import", external_id="ROW-42")

    def test_str_of_parsed_alias_reproduces_the_original(self) -> None:
        parsed = parse_source_alias("servicenow:CMDB-1234")
        assert str(parsed) == "servicenow:CMDB-1234"

    @pytest.mark.parametrize(
        "namespace",
        ["", "Servicenow", "1starts-with-digit", "has space", "a" * 65],
    )
    def test_build_rejects_a_malformed_namespace(self, namespace: str) -> None:
        with pytest.raises(IdentifierError):
            build_source_alias(namespace, "external-id")

    @pytest.mark.parametrize("external_id", ["", "has:colon"])
    def test_build_rejects_a_malformed_external_id(self, external_id: str) -> None:
        with pytest.raises(IdentifierError):
            build_source_alias("servicenow", external_id)

    def test_build_rejects_an_external_id_over_the_length_limit(self) -> None:
        with pytest.raises(IdentifierError):
            build_source_alias("servicenow", "x" * 256)

    def test_parse_rejects_a_value_with_no_separator(self) -> None:
        with pytest.raises(IdentifierError):
            parse_source_alias("no-namespace-separator")


class TestExternalReference:
    def test_build_then_parse_round_trips(self) -> None:
        org_id = uuid.uuid4()
        entity_id = uuid.uuid4()
        ref = build_external_reference("ai_system", org_id, entity_id)
        assert ref == f"urn:agentguard:ai_system:{org_id}:{entity_id}"

        parsed = parse_external_reference(ref)
        assert parsed == ExternalReference(
            entity_type="ai_system", organization_id=org_id, entity_id=entity_id
        )

    def test_str_of_parsed_reference_reproduces_the_original(self) -> None:
        org_id = uuid.uuid4()
        entity_id = uuid.uuid4()
        ref = build_external_reference("model_registry_entry", org_id, entity_id)
        assert str(parse_external_reference(ref)) == ref

    def test_build_rejects_a_malformed_entity_type(self) -> None:
        with pytest.raises(IdentifierError):
            build_external_reference("AI-System", uuid.uuid4(), uuid.uuid4())

    @pytest.mark.parametrize(
        "value",
        [
            "not-a-reference-at-all",
            "urn:other-scheme:ai_system:11111111-1111-4111-8111-111111111111:"
            "22222222-2222-4222-8222-222222222222",
            "urn:agentguard:AI-System:11111111-1111-4111-8111-111111111111:"
            "22222222-2222-4222-8222-222222222222",
            "urn:agentguard:ai_system:not-a-uuid:22222222-2222-4222-8222-222222222222",
            "urn:agentguard:ai_system:11111111-1111-4111-8111-111111111111:not-a-uuid",
        ],
    )
    def test_parse_rejects_malformed_references(self, value: str) -> None:
        with pytest.raises(IdentifierError):
            parse_external_reference(value)

    def test_parse_distinguishes_entity_type_so_a_registry_mix_up_is_detectable(self) -> None:
        org_id = uuid.uuid4()
        entity_id = uuid.uuid4()
        ai_system_ref = build_external_reference("ai_system", org_id, entity_id)
        agent_ref = build_external_reference("agent_registry_entry", org_id, entity_id)

        # Same org/entity id, different entity_type - callers that check
        # entity_type before trusting a reference catch a mix-up here.
        assert parse_external_reference(ai_system_ref).entity_type == "ai_system"
        assert parse_external_reference(agent_ref).entity_type == "agent_registry_entry"
        assert ai_system_ref != agent_ref


class TestCorrelationId:
    @pytest.mark.parametrize(
        "value", ["a", "A1_b2-C3", "0" * 128, "01d5d5b086d14358ace433281731ecd2"]
    )
    def test_accepts_well_formed_ids(self, value: str) -> None:
        assert validate_correlation_id(value) == value

    @pytest.mark.parametrize(
        "value",
        ["", "0" * 129, "has space", "has:colon", "has/slash", "has\nnewline"],
    )
    def test_rejects_malformed_ids(self, value: str) -> None:
        with pytest.raises(IdentifierError):
            validate_correlation_id(value)


class TestVersionLabel:
    @pytest.mark.parametrize("value", ["1.2.3", "gpt-4o-2024-08-06", "v1", "x" * 100])
    def test_accepts_well_formed_labels(self, value: str) -> None:
        assert validate_version_label(value) == value

    @pytest.mark.parametrize("value", ["", "has space", "  ", "x" * 101])
    def test_rejects_malformed_labels(self, value: str) -> None:
        with pytest.raises(IdentifierError):
            validate_version_label(value)
