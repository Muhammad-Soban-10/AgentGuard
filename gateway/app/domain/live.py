"""Authenticated prompts use the backend policy and model together."""

import httpx
from fastapi import HTTPException

from app.core.config import settings
from app.schemas.envelope import GatewayEnvelope
from app.schemas.events import PromptPayload


async def guarded_completion(
    envelope: GatewayEnvelope, payload: PromptPayload
) -> dict[str, object]:
    if not settings.model_gateway_token:
        raise HTTPException(503, "Model gateway is not configured. Run the local AI launcher.")
    if len(payload.text) > 6000:
        raise HTTPException(422, "Live prompts are limited to 6000 characters.")
    try:
        async with httpx.AsyncClient(timeout=110, trust_env=False) as client:
            response = await client.post(
                settings.api_base_url.rstrip("/") + "/api/v1/knowledge/completion",
                json={"text": payload.text},
                headers={"X-Model-Token": settings.model_gateway_token},
            )
        blocked = response.status_code == 422
        output = None
        if not blocked:
            response.raise_for_status()
            output = response.json()["answer"]
            if not isinstance(output, str) or not output.strip():
                raise ValueError("Missing model output")
    except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
        raise HTTPException(503, "Guarded model service unavailable.") from exc
    return {
        "correlation_id": envelope.correlation_id,
        "session_id": envelope.session_id,
        "action_id": envelope.action_id,
        "organization_id": str(envelope.organization_id),
        "event_type": envelope.event_type,
        "decision": "BLOCK" if blocked else "ALLOW",
        "upstream_output": output,
        "pre_hook_results": ["prompt rejected" if blocked else "prompt inspected"],
        "post_hook_results": [] if blocked else ["output DLP applied"],
    }
