"""Output/DLP/Action Validation orchestration (AG-T066-T069; ADR-0001's
`app/services/<module>_service.py`).

`validate_output`/`scan_output`/`decide_destination` are thin re-exports of
their pure domain functions - they need no DB access, so they are exposed
here only so every module still has one predictable service entry point
per ADR-0001, the same as `app.services.tool_authorization_service`
re-exposing its own pure classification/policy functions alongside its
DB-backed ones. `verify_and_record_action_effect` is the one function in
this module that actually touches the database - it is where AG-T069's
pure comparison (`app.domain.output_validation.effect_verification`) meets
persistence."""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from app.core.org_scope import OrganizationScope
from app.domain.output_validation.destination_policy import (
    DestinationDecision,
    evaluate_destination_policy,
)
from app.domain.output_validation.dlp_scan import DlpScanResult, scan_output_for_leaks
from app.domain.output_validation.effect_verification import (
    EffectVerificationResult,
    verify_action_effect,
)
from app.domain.output_validation.enums import DestinationType
from app.domain.output_validation.models import ActionEffectRecord
from app.domain.output_validation.schema_check import (
    OutputSchemaValidationResult,
    validate_output_schema,
)
from app.domain.tool_authorization.models import ExecutionToken
from app.repositories.output_validation_repository import ActionEffectRecordRepository


def validate_output(
    output: object, expected_schema: dict[str, object]
) -> OutputSchemaValidationResult:
    return validate_output_schema(output, expected_schema)


def scan_output(text: str) -> DlpScanResult:
    return scan_output_for_leaks(text)


def decide_destination(*, destination: DestinationType, text: str) -> DestinationDecision:
    return evaluate_destination_policy(
        destination=destination, dlp_result=scan_output_for_leaks(text)
    )


def verify_and_record_action_effect(
    session: Session,
    scope: OrganizationScope,
    *,
    execution_token: ExecutionToken,
    observed_tool_registry_entry_id: uuid.UUID,
    observed_target: str,
    observed_arguments_digest: str,
    expected_effect_digest: str,
    observed_effect_digest: str,
) -> tuple[ActionEffectRecord, EffectVerificationResult]:
    result = verify_action_effect(
        token_tool_registry_entry_id=execution_token.tool_registry_entry_id,
        token_target=execution_token.target,
        token_arguments_digest=execution_token.arguments_digest,
        observed_tool_registry_entry_id=observed_tool_registry_entry_id,
        observed_target=observed_target,
        observed_arguments_digest=observed_arguments_digest,
        expected_effect_digest=expected_effect_digest,
        observed_effect_digest=observed_effect_digest,
    )
    record = ActionEffectRecordRepository(session, scope).add(
        ActionEffectRecord(
            execution_token_id=execution_token.id,
            tool_registry_entry_id=execution_token.tool_registry_entry_id,
            expected_effect_digest=expected_effect_digest,
            observed_effect_digest=observed_effect_digest,
            matched=result.matched,
            reason_codes=list(result.reason_codes),
        )
    )
    return record, result


__all__ = [
    "decide_destination",
    "scan_output",
    "validate_output",
    "verify_and_record_action_effect",
]
