import json
import logging
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi import Response as FastAPIResponse
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, ValidationError

from app.core.config import settings
from app.core.metrics import metrics_payload
from app.core.observability import (
    SERVICE_NAME,
    ObservabilityMiddleware,
    bind_action_id,
    bind_correlation_id,
    bind_organization_id,
    bind_session_id,
    configure_logging,
    configure_tracing,
    trace_current_span,
)
from app.domain.live import guarded_completion
from app.domain.proxy_service import handle_proxy_request
from app.domain.streaming_proxy_service import StreamOutcome, stream_proxy_response
from app.domain.upstream import FixtureUpstreamModelClient
from app.schemas.body_limits import enforce_max_body_bytes
from app.schemas.envelope import GatewayEnvelope
from app.schemas.events import PromptPayload, validate_event_payload
from app.security.client_auth import (
    require_client_authorized_for_organization,
    resolve_gateway_client,
)
from app.security.redaction import redact_mapping

_stream_logger = logging.getLogger("agentguard.gateway.stream")
_event_logger = logging.getLogger("agentguard.gateway.event")

configure_logging(SERVICE_NAME, level=settings.log_level)
_tracer_provider = configure_tracing(
    SERVICE_NAME, otlp_endpoint=settings.otel_exporter_otlp_endpoint or None
)

app = FastAPI(title="AgentGuard Gateway", version="0.1.0", docs_url="/gateway/docs")
app.add_middleware(
    ObservabilityMiddleware,
    tracer=_tracer_provider.get_tracer(SERVICE_NAME),
    service_name=SERVICE_NAME,
)


@app.get("/metrics", tags=["observability"])
async def metrics() -> FastAPIResponse:
    payload, content_type = metrics_payload()
    return FastAPIResponse(content=payload, media_type=content_type)


class InspectRequest(BaseModel):
    organization_id: str
    correlation_id: str
    event_type: str = Field(pattern="^(prompt|context|tool_call|tool_result|output)$")
    payload: dict[str, Any]


@app.get("/health/live")
async def live() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/health/ready")
async def ready() -> dict[str, object]:
    return {
        "status": "ready",
        "environment": settings.app_env,
        "sandbox_actions_enabled": settings.sandbox_actions_enabled,
        "high_risk_actions_enabled": settings.high_risk_actions_enabled,
    }


@app.post("/inspect")
async def inspect(request: InspectRequest) -> dict[str, object]:
    # Starter only: no hard-coded final security decision logic.
    # Replace with versioned policy hooks during implementation.
    return {
        "correlation_id": request.correlation_id,
        "decision": "OBSERVE_ONLY",
        "starter_template": True,
        "notes": "Implement real versioned security policy hooks under AG-T023 onward.",
    }


_upstream_client = FixtureUpstreamModelClient()


async def _authenticate_and_validate_request(request: Request) -> tuple[GatewayEnvelope, BaseModel]:
    """The shared preamble both `/v1/proxy` and `/v1/proxy/stream` run
    before any upstream call: authenticate the gateway client -> enforce
    the bounded body size -> validate the canonical envelope -> validate
    the event-type-specific payload -> authorize the client for the
    envelope's organization -> assign/bind correlation/session/action ids
    (AG-T023-AG-T026).
    """
    identity = resolve_gateway_client(request, settings=settings)

    raw_body = await request.body()
    enforce_max_body_bytes(raw_body, max_body_bytes=settings.gateway_max_body_bytes)

    try:
        parsed_body = json.loads(raw_body)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=422, detail=f"invalid JSON body: {exc}") from exc

    try:
        envelope = GatewayEnvelope.model_validate(parsed_body)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    require_client_authorized_for_organization(identity, envelope.organization_id)

    try:
        payload = validate_event_payload(envelope.event_type, envelope.payload)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    bind_correlation_id(envelope.correlation_id)
    bind_organization_id(str(envelope.organization_id))
    bind_session_id(envelope.session_id)
    bind_action_id(envelope.action_id)

    # AG-T029: the envelope payload is caller-supplied and unvalidated for
    # *content* (only shape/size, by this point) - prompt text, tool
    # arguments and tool results can all legitimately contain secrets or
    # PII a caller pasted in without thinking about it. Redact before this
    # ever reaches a log line, not after.
    _event_logger.info(
        "gateway event received",
        extra={
            "gateway_event_type": envelope.event_type,
            "payload": {} if settings.live_model else redact_mapping(envelope.payload),
        },
    )

    return envelope, payload


def _current_trace_id() -> str:
    span = trace_current_span()
    return format(span.get_span_context().trace_id, "032x") if span is not None else "-"


@app.post("/v1/proxy", tags=["gateway"])
async def proxy(request: Request) -> dict[str, object]:
    """The real (non-starter) synchronous proxy path (AG-T023-AG-T027)."""
    envelope, payload = await _authenticate_and_validate_request(request)

    if settings.live_model and isinstance(payload, PromptPayload):
        return {**await guarded_completion(envelope, payload), "trace_id": _current_trace_id()}
    result = await handle_proxy_request(envelope, payload, upstream=_upstream_client)

    return {**result.as_dict(), "trace_id": _current_trace_id()}


@app.post("/v1/proxy/stream", tags=["gateway"])
async def proxy_stream(request: Request) -> StreamingResponse:
    """The streaming counterpart of `/v1/proxy` (AG-T028): only a `prompt`
    event has anything to stream. `stream_proxy_response` handles the
    bounded buffer and final validation pass; `_log_stream_outcome` is the
    evidence sink until AG-T032's real outbox exists.
    """
    envelope, payload = await _authenticate_and_validate_request(request)
    if not isinstance(payload, PromptPayload):
        raise HTTPException(
            status_code=422, detail=f"event_type={envelope.event_type!r} has nothing to stream"
        )

    if settings.live_model:
        # Withhold output until the complete response has passed DLP.
        result = await guarded_completion(envelope, payload)
        if result["decision"] == "BLOCK":
            raise HTTPException(422, "Question rejected by the prompt policy.")
        return StreamingResponse(iter([str(result["upstream_output"])]), media_type="text/plain")

    def _log_stream_outcome(outcome: StreamOutcome) -> None:
        _stream_logger.info(
            "gateway stream finished",
            extra={
                "stream_status": outcome.status,
                "stream_decision": outcome.decision,
                "correlation_id": outcome.correlation_id,
            },
        )

    generator = stream_proxy_response(
        envelope,
        payload,
        upstream=_upstream_client,
        max_buffer_bytes=settings.gateway_stream_buffer_bytes,
        on_outcome=_log_stream_outcome,
    )
    return StreamingResponse(generator, media_type="text/plain")
