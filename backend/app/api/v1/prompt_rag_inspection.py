"""Prompt/RAG inspection API route (AG-T045; ADR-0001: routers stay thin,
one service-method call per endpoint).

Read-only by nature (it performs no writes, and its inputs are the
caller's own prompt/RAG content, not a stored resource), so it is gated
on `Permission.READ` like every other list/get endpoint in the registry
router (AG-T012-T018) - the same documented judgment call that router's
own module docstring already makes for its category mapping.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import CurrentPrincipalDep
from app.schemas.prompt_rag_inspection import (
    PromptRagInspectionRequest,
    PromptRagInspectionResponse,
)
from app.security.authorization import require_permission
from app.security.permissions import Permission
from app.services.prompt_rag_inspection_service import run_inspection

router = APIRouter(prefix="/prompt-rag", tags=["prompt-rag"])

ReadPrincipalDep = Annotated[CurrentPrincipalDep, Depends(require_permission(Permission.READ))]


@router.post("/inspect", response_model=PromptRagInspectionResponse)
def inspect_prompt_and_rag_context(
    payload: PromptRagInspectionRequest, _principal: ReadPrincipalDep
) -> PromptRagInspectionResponse:
    return run_inspection(payload)


__all__ = ["router"]
