"""Private document library and a shared, guarded model endpoint."""

from hmac import compare_digest
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import IntegrityError

from app.api.deps import OrganizationContextDep
from app.api.v1.approval import DbDep, ReadPrincipalDep
from app.core.config import settings
from app.core.org_scope import OrganizationScope
from app.domain.audit.enums import AuditAction
from app.security.authorization import require_permission
from app.security.permissions import Permission
from app.services import audit_service, guarded_model
from app.services.knowledge import Answer, Document, Library, extract

router = APIRouter(prefix="/knowledge", tags=["knowledge"])
manage = Depends(require_permission(Permission.CONNECTOR_ADMIN))


def library(db: DbDep, context: OrganizationContextDep, principal: ReadPrincipalDep) -> Library:
    return Library(db, OrganizationScope(context), principal.subject)


PrivateLibrary = Annotated[Library, Depends(library)]


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=500)
    document_id: UUID | None = None


class ModelPrompt(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    text: str = Field(min_length=1, max_length=6000)


@router.get("/status")
def status(principal: ReadPrincipalDep) -> dict[str, str | bool]:
    return {"model": settings.model_name, "ready": guarded_model.ready()}


@router.get("/documents")
def documents(lib: PrivateLibrary) -> list[Document]:
    return lib.documents()


@router.post("/documents", dependencies=[manage], status_code=201)
async def upload(
    request: Request, lib: PrivateLibrary, name: str, principal: ReadPrincipalDep
) -> Document:
    name = name.strip()
    if not name or len(name) > 180 or not name.isprintable() or "/" in name or "\\" in name:
        raise HTTPException(422, "Invalid document name.")
    data = bytearray()
    async for part in request.stream():
        if len(data) + len(part) > 2_000_000:
            raise HTTPException(413, "Choose a file no larger than 2 MB.")
        data.extend(part)
    text = await run_in_threadpool(extract, name, bytes(data))
    try:
        doc = await run_in_threadpool(lib.add, name, text)
        await run_in_threadpool(
            audit_service.record_for_principal,
            lib.db,
            lib.scope,
            principal,
            action=AuditAction.STATE_CHANGE,
            target_type="knowledge_document",
            target_id=doc.id,
            reason="Private document indexed",
            change_summary={"chunks": doc.chunks},
        )
        return doc
    except IntegrityError as exc:
        raise HTTPException(
            409, "Could not save this document. Check for a duplicate name."
        ) from exc


@router.delete("/documents/{doc_id}", dependencies=[manage], status_code=204)
def remove(doc_id: UUID, lib: PrivateLibrary, principal: ReadPrincipalDep) -> None:
    lib.remove(doc_id)
    audit_service.record_for_principal(
        lib.db,
        lib.scope,
        principal,
        action=AuditAction.STATE_CHANGE,
        target_type="knowledge_document",
        target_id=doc_id,
        reason="Private document removed",
    )


@router.post("/ask")
def ask(body: Question, lib: PrivateLibrary, principal: ReadPrincipalDep) -> Answer:
    result = lib.ask(body.question, body.document_id)
    audit_service.record_for_principal(
        lib.db,
        lib.scope,
        principal,
        action=AuditAction.EVIDENCE_ACCESS,
        target_type="knowledge_library",
        target_id=lib.source_id,
        reason="Document search",
        change_summary={
            "generated": result.generated,
            "passages": len(result.sources),
            "excluded": result.excluded,
            "model": settings.model_name,
        },
    )
    return result


@router.post("/completion", include_in_schema=False)
def completion(body: ModelPrompt, x_model_token: Annotated[str, Header()]) -> dict[str, str]:
    # The gateway has already checked the client credential and organization.
    # This route never receives a library id or permits access to stored content.
    token = settings.model_gateway_token
    if not token or not compare_digest(token.encode(), x_model_token.encode()):
        raise HTTPException(403, "Model access denied.")
    prompt = guarded_model.check_question(body.text)
    return {"answer": guarded_model.generate(prompt, [])}
