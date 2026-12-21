"""The single, standard error envelope for every HTTP response (spec §5.5).

The specification fixes the exact shape of a failed response:

```json
{
  "error": {
    "code": "stable_error_code",
    "message": "Human-readable safe message",
    "request_id": "uuid",
    "details": [{"field": "optional", "reason": "validation reason"}]
  }
}
```

FastAPI's own default (`{"detail": ...}`) satisfies none of it: no stable
machine-readable `code`, no `request_id` a user can quote back to an
operator, and validation failures come back in a framework-specific shape.
`install_error_handlers()` replaces every default handler so *every* error
path - a raised `HTTPException`, a Pydantic validation failure, a database
constraint violation, a deliberate domain error, or an unhandled exception -
produces this one envelope.

Two rules the handlers hold to, both from §5.5 and §8.2 ("denied responses
must not reveal existence of other-organization records"):

- **`message` is always safe to show a user.** Raw exception text, driver
  errors and stack traces never reach it; the unhandled-exception handler
  logs the real exception server-side and returns a fixed generic message.
- **`code` is stable.** It is part of the API contract, so callers can
  branch on it. Adding a code is a compatible change; renaming one is not.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, ConfigDict
from sqlalchemy.exc import IntegrityError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse

from app.core.observability import current_request_id

_logger = logging.getLogger("agentguard.error")


class ErrorDetail(BaseModel):
    """One field-level reason. `field` is omitted for errors that are not
    attributable to a single input field."""

    model_config = ConfigDict(extra="forbid")

    field: str | None = None
    reason: str


class ErrorBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    message: str
    request_id: str
    details: list[ErrorDetail] = []


class ErrorEnvelope(BaseModel):
    """Declared as the response model for error status codes so the exported
    OpenAPI document describes the real error shape, not FastAPI's default
    `HTTPValidationError`."""

    model_config = ConfigDict(extra="forbid")

    error: ErrorBody


# Stable codes. Part of the published contract - see module docstring.
CODE_VALIDATION_ERROR = "validation_error"
CODE_UNAUTHENTICATED = "unauthenticated"
CODE_PERMISSION_DENIED = "permission_denied"
CODE_NOT_FOUND = "not_found"
CODE_CONFLICT = "conflict"
CODE_PAYLOAD_TOO_LARGE = "payload_too_large"
CODE_RATE_LIMITED = "rate_limited"
CODE_UNPROCESSABLE = "unprocessable_entity"
CODE_INTERNAL_ERROR = "internal_error"

# Fallback mapping for a bare `HTTPException(status_code=...)` raised
# anywhere in the codebase that does not name its own code.
_STATUS_TO_CODE: dict[int, str] = {
    400: CODE_VALIDATION_ERROR,
    401: CODE_UNAUTHENTICATED,
    403: CODE_PERMISSION_DENIED,
    404: CODE_NOT_FOUND,
    409: CODE_CONFLICT,
    413: CODE_PAYLOAD_TOO_LARGE,
    422: CODE_UNPROCESSABLE,
    429: CODE_RATE_LIMITED,
}

_GENERIC_MESSAGES: dict[int, str] = {
    400: "the request was not valid",
    401: "authentication is required",
    403: "the authenticated principal is not permitted to perform this action",
    404: "the requested resource does not exist",
    409: "the request conflicts with an existing record",
    413: "the request payload is too large",
    422: "the request could not be processed",
    429: "too many requests",
    500: "an internal error occurred",
}


class AgentGuardError(Exception):
    """A deliberate, already-safe domain/application error.

    Services raise this (rather than `HTTPException`) when they want to name
    a stable `code` without importing FastAPI into the domain layer.
    """

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status_code: int = 400,
        details: list[ErrorDetail] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details or []


def build_error_response(
    *,
    status_code: int,
    code: str,
    message: str,
    details: list[ErrorDetail] | None = None,
) -> JSONResponse:
    """Render one `ErrorEnvelope` as a JSON response, stamping the current
    request's id so a user can quote it in a support request."""
    envelope = ErrorEnvelope(
        error=ErrorBody(
            code=code,
            message=message,
            request_id=current_request_id() or "-",
            details=details or [],
        )
    )
    return JSONResponse(status_code=status_code, content=jsonable_encoder(envelope))


def _details_from_validation_error(exc: RequestValidationError) -> list[ErrorDetail]:
    details: list[ErrorDetail] = []
    for error in exc.errors():
        location = [str(part) for part in error.get("loc", ()) if part not in ("body", "query")]
        details.append(
            ErrorDetail(
                field=".".join(location) or None,
                reason=str(error.get("msg", "invalid value")),
            )
        )
    return details


def install_error_handlers(app: FastAPI) -> None:
    """Replace FastAPI's default error responses with the §5.5 envelope."""

    @app.exception_handler(AgentGuardError)
    async def _agentguard_error(_request: Request, exc: AgentGuardError) -> JSONResponse:
        return build_error_response(
            status_code=exc.status_code,
            code=exc.code,
            message=exc.message,
            details=exc.details,
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
        return build_error_response(
            status_code=422,
            code=CODE_VALIDATION_ERROR,
            message="the request failed validation",
            details=_details_from_validation_error(exc),
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        status_code = exc.status_code
        code = _STATUS_TO_CODE.get(status_code, CODE_INTERNAL_ERROR)
        # `HTTPException(detail=...)` text is written by this codebase (never
        # by a driver or third party), so it is safe to surface directly;
        # anything non-string falls back to the generic message for its
        # status rather than being str()'d into the response.
        detail: Any = exc.detail
        message = (
            detail
            if isinstance(detail, str) and detail
            else _GENERIC_MESSAGES.get(status_code, "the request could not be completed")
        )
        return build_error_response(status_code=status_code, code=code, message=message)

    @app.exception_handler(IntegrityError)
    async def _integrity_error(_request: Request, exc: IntegrityError) -> JSONResponse:
        """A database constraint violation (e.g. a registry entity's
        per-organization unique name) is a client error, not a server error.
        The raw driver message is logged, never returned - it leaks schema
        and constraint-name internals."""
        _logger.warning("integrity error: %s", exc.__class__.__name__, exc_info=exc)
        return build_error_response(
            status_code=409,
            code=CODE_CONFLICT,
            message=_GENERIC_MESSAGES[409],
        )

    @app.exception_handler(Exception)
    async def _unhandled_error(_request: Request, exc: Exception) -> JSONResponse:
        _logger.exception("unhandled exception", exc_info=exc)
        return build_error_response(
            status_code=500,
            code=CODE_INTERNAL_ERROR,
            message=_GENERIC_MESSAGES[500],
        )


#: Reusable OpenAPI `responses=` fragment so error status codes document the
#: real envelope instead of FastAPI's default `HTTPValidationError`.
ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    400: {"model": ErrorEnvelope, "description": "Invalid request"},
    401: {"model": ErrorEnvelope, "description": "Authentication required"},
    403: {"model": ErrorEnvelope, "description": "Permission denied"},
    404: {"model": ErrorEnvelope, "description": "Not found"},
    409: {"model": ErrorEnvelope, "description": "Conflict"},
    422: {"model": ErrorEnvelope, "description": "Validation failed"},
    500: {"model": ErrorEnvelope, "description": "Internal error"},
}


__all__ = [
    "CODE_CONFLICT",
    "CODE_INTERNAL_ERROR",
    "CODE_NOT_FOUND",
    "CODE_PAYLOAD_TOO_LARGE",
    "CODE_PERMISSION_DENIED",
    "CODE_RATE_LIMITED",
    "CODE_UNAUTHENTICATED",
    "CODE_UNPROCESSABLE",
    "CODE_VALIDATION_ERROR",
    "ERROR_RESPONSES",
    "AgentGuardError",
    "ErrorBody",
    "ErrorDetail",
    "ErrorEnvelope",
    "build_error_response",
    "install_error_handlers",
]
