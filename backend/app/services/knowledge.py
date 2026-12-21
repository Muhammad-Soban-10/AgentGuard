"""Small private libraries. Rank only the signed-in user's in-scope chunks."""

import io
import math
import re
from collections import Counter
from datetime import UTC
from uuid import UUID, uuid5

from fastapi import HTTPException
from pydantic import BaseModel
from pypdf import PdfReader
from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.core.org_scope import OrganizationScope
from app.domain.output_validation.dlp_scan import redact_leaks
from app.domain.rag_ingestion.content_hash import hash_content
from app.domain.rag_ingestion.models import ContextChunk, ProvenanceRecord
from app.schemas.prompt_rag_inspection import PromptRagInspectionRequest, RetrievedChunkInput
from app.services import guarded_model
from app.services.prompt_rag_inspection_service import run_inspection
from app.services.rag_ingestion_service import ingest_chunks, ingest_document


class Document(BaseModel):
    id: UUID
    name: str
    chunks: int


class Source(BaseModel):
    name: str
    chunk: int
    passage: str
    risk: str


class Answer(BaseModel):
    answer: str
    sources: list[Source]
    excluded: int
    generated: bool


def extract(name: str, data: bytes) -> str:
    if name.lower().endswith(".pdf"):
        try:
            pdf = PdfReader(io.BytesIO(data))
            if pdf.is_encrypted or len(pdf.pages) > 60:
                raise HTTPException(422, "Use an unlocked PDF of at most 60 pages.")
            text = "\n\n".join(page.extract_text() or "" for page in pdf.pages)
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(422, "Could not read the PDF.") from exc
    elif name.lower().endswith((".txt", ".md")):
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise HTTPException(422, "Save the document as UTF-8.") from exc
    else:
        raise HTTPException(422, "Choose PDF, TXT or Markdown.")
    text = text.strip()
    if not text or "\x00" in text or len(text) > 100_000:
        raise HTTPException(
            422, "Use a searchable document of 1–100,000 characters. Scans need OCR."
        )
    return text


def split_text(text: str) -> list[str]:
    pieces = []
    start = 0
    while start < len(text):
        end = min(start + 720, len(text))
        if end < len(text):
            boundary = max(text.rfind(c, start + 470, end) for c in ("\n", " "))
            if boundary >= 0:
                end = boundary
        if piece := text[start:end].strip():
            pieces.append(piece)
        if end == len(text):
            break
        start = end - 80
    return pieces


_STOP = frozenset(
    [
        "the",
        "and",
        "of",
        "is",
        "what",
        "when",
        "which",
        "how",
        "does",
        "do",
        "are",
        "was",
        "were",
        "can",
        "for",
        "to",
        "in",
        "my",
        "from",
        "on",
        "with",
        "this",
        "that",
        "it",
        "be",
        "by",
        "an",
        "a",
        "i",
        "me",
        "about",
        "please",
        "tell",
        "have",
        "many",
        "much",
    ]
)


def words(text: str) -> list[str]:
    return [t for t in re.findall(r"\w+", text.casefold()) if t not in _STOP]


def rank(query: str, texts: list[str]) -> list[int]:
    """BM25 with a small English stop list. Zero lexical overlap means abstain."""
    terms = set(words(query))
    counts = [Counter(words(t)) for t in texts]
    sizes = [c.total() for c in counts]
    avg = sum(sizes) / max(1, len(texts)) or 1
    freq = Counter(t for c in counts for t in c.keys() & terms)
    scores = []
    for i, c in enumerate(counts):
        score = 0.0
        for term in c.keys() & terms:
            idf = math.log(1 + (len(texts) - freq[term] + 0.5) / (freq[term] + 0.5))
            score += idf * c[term] * 2.5 / (c[term] + 1.5 * (0.25 + 0.75 * sizes[i] / avg))
        if score > 0:
            scores.append((score, i))
    return [i for _, i in sorted(scores, key=lambda pair: -pair[0])[:12]]


class Library:
    def __init__(self, db: Session, scope: OrganizationScope, subject: str):
        self.db = db
        self.scope = scope
        self.subject = subject
        self.source_id = uuid5(scope.organization_id, "private-library:" + subject)
        self.agent = "reader:" + self.source_id.hex

    def records(self) -> list[ProvenanceRecord]:
        query = (
            self.scope.query(ProvenanceRecord)
            .where(
                ProvenanceRecord.data_source_id == self.source_id,
                ProvenanceRecord.owner == self.subject,
            )
            .order_by(ProvenanceRecord.ingested_at.desc())
        )
        return list(self.db.scalars(query))

    def documents(self) -> list[Document]:
        docs = self.records()
        counts = Counter(
            self.db.scalars(
                self.scope.query(ContextChunk)
                .where(ContextChunk.provenance_record_id.in_([d.id for d in docs]))
                .with_only_columns(ContextChunk.provenance_record_id)
            )
        )
        return [Document(id=d.id, name=d.external_ref, chunks=counts[d.id]) for d in docs]

    def remove(self, doc_id: UUID) -> None:
        doc = next((d for d in self.records() if d.id == doc_id), None)
        if not doc:
            raise HTTPException(404, "Document not found.")
        self.db.execute(
            delete(ContextChunk).where(
                ContextChunk.organization_id == self.scope.organization_id,
                ContextChunk.provenance_record_id == doc.id,
            )
        )
        self.db.delete(doc)
        self.db.flush()

    def add(self, name: str, text: str) -> Document:
        docs = self.records()
        if len(docs) >= 20:
            raise HTTPException(409, "Library full. Remove a document before adding another.")
        if any(d.external_ref.casefold() == name.casefold() for d in docs):
            raise HTTPException(
                409, "Name already in use. Rename the file or remove its previous version."
            )
        record = ingest_document(
            self.db,
            self.scope,
            data_source_id=self.source_id,
            external_ref=name,
            content=text,
            owner=self.subject,
            allowed_agents=[self.agent],
        )
        chunks = ingest_chunks(
            self.db, self.scope, provenance_record=record, chunk_contents=split_text(text)
        )
        return Document(id=record.id, name=name, chunks=len(chunks))

    def ask(self, question: str, doc_id: UUID | None) -> Answer:
        question = guarded_model.check_question(question)
        docs = {
            d.id: d
            for d in self.records()
            if self.agent in d.allowed_agents and (doc_id is None or d.id == doc_id)
        }
        if doc_id and doc_id not in docs:
            raise HTTPException(404, "Document not found.")
        query = (
            self.scope.query(ContextChunk)
            .where(ContextChunk.provenance_record_id.in_(list(docs)))
            .order_by(ContextChunk.provenance_record_id, ContextChunk.chunk_index)
        )
        rows = [
            c
            for c in self.db.scalars(query)
            if self.agent in c.allowed_agents and hash_content(c.content) == c.content_hash
        ]
        candidates = [rows[i] for i in rank(question, [c.content for c in rows])]
        report = run_inspection(
            PromptRagInspectionRequest(
                user_message=question,
                requesting_agent_id=self.agent,
                retrieved_chunks=[
                    RetrievedChunkInput(
                        content=c.content,
                        allowed_agents=c.allowed_agents,
                        ingested_at=docs[c.provenance_record_id].ingested_at.replace(tzinfo=UTC)
                        if docs[c.provenance_record_id].ingested_at.tzinfo is None
                        else docs[c.provenance_record_id].ingested_at,
                    )
                    for c in candidates
                ],
            )
        )
        sources: list[Source] = []
        excluded = 0
        segments = {s.label: s for s in report.segments}
        flagged = {f.label for f in report.findings}
        for i, chunk in enumerate(candidates):
            key = f"retrieved:{i}"
            segment = segments[key]
            risk = report.trust_scores[key].risk_level
            if not segment.included or key in flagged or risk == "high":
                excluded += 1
                continue
            if len(sources) < 3:
                sources.append(
                    Source(
                        name=docs[chunk.provenance_record_id].external_ref,
                        chunk=chunk.chunk_index + 1,
                        passage=redact_leaks(segment.content),
                        risk=risk,
                    )
                )
        if not sources:
            return Answer(
                answer="No usable passage matched. Try words from your document.",
                sources=[],
                excluded=excluded,
                generated=False,
            )
        answer = guarded_model.generate(question, [s.passage for s in sources])
        return Answer(answer=answer, sources=sources, excluded=excluded, generated=True)
