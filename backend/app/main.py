from fastapi import FastAPI
from fastapi import Response as FastAPIResponse

from app.api.v1.router import router as v1_router
from app.core.config import settings
from app.core.errors import install_error_handlers
from app.core.metrics import metrics_payload
from app.core.observability import (
    SERVICE_NAME,
    ObservabilityMiddleware,
    configure_logging,
    configure_tracing,
)

configure_logging(SERVICE_NAME, level=settings.log_level)
_tracer_provider = configure_tracing(
    SERVICE_NAME, otlp_endpoint=settings.otel_exporter_otlp_endpoint or None
)

app = FastAPI(
    title="AgentGuard API",
    version=settings.app_version,
    openapi_url="/api/v1/openapi.json",
    docs_url="/api/docs",
)
app.add_middleware(
    ObservabilityMiddleware,
    tracer=_tracer_provider.get_tracer(SERVICE_NAME),
    service_name=SERVICE_NAME,
)
# Spec §5.5: one standard error envelope on every failure path, including
# validation errors, database constraint violations and unhandled
# exceptions. Replaces the ad-hoc `{"detail": ...}` handler this file used
# to carry.
install_error_handlers(app)


@app.get("/metrics", tags=["observability"])
async def metrics() -> FastAPIResponse:
    payload, content_type = metrics_payload()
    return FastAPIResponse(content=payload, media_type=content_type)


@app.get("/health/live", tags=["health"])
async def live() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/health/ready", tags=["health"])
async def ready() -> dict[str, object]:
    return {
        "status": "ready",
        "environment": settings.app_env,
        "version": settings.app_version,
        "sandbox_actions_enabled": settings.sandbox_actions_enabled,
        "high_risk_actions_enabled": settings.high_risk_actions_enabled,
    }


app.include_router(v1_router, prefix=settings.api_v1_prefix)
