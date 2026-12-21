from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.core.org_scope import OrganizationContext, OrganizationScope
from app.services import guarded_model
from app.services.knowledge import Library, extract, rank, split_text


def test_chunks_and_ranking():
    chunks = split_text("x" * 800 + " The warranty lasts 17 months.")
    assert max(map(len, chunks)) <= 720
    assert rank("What is the warranty?", chunks) == [1]
    assert rank("warranty", ["apple", "warranty", "warranty warranty"])[0] == 2


def test_document_lifecycle(sqlite_session, monkeypatch):
    scope = OrganizationScope(OrganizationContext(uuid4()))
    lib = Library(sqlite_session, scope, "owner")
    doc = lib.add("guide.txt", "The Aurora warranty lasts 17 months.")
    assert lib.documents() == [doc]
    with pytest.raises(HTTPException) as duplicate:
        lib.add("guide.txt", "Other")
    assert duplicate.value.status_code == 409
    calls = []

    def generate(question, passages):
        calls.append(passages)
        return "17 months [1]"

    monkeypatch.setattr(guarded_model, "generate", generate)
    for other in (
        Library(sqlite_session, scope, "another"),
        Library(sqlite_session, OrganizationScope(OrganizationContext(uuid4())), "owner"),
    ):
        assert other.documents() == []
        assert not other.ask("Aurora", None).generated
        with pytest.raises(HTTPException):
            other.remove(doc.id)
    assert not lib.ask("Where is Mars?", None).generated
    assert not calls
    answer = lib.ask("How long is the Aurora warranty?", doc.id)
    assert answer.generated and answer.sources[0].name == doc.name
    assert calls == [["The Aurora warranty lasts 17 months."]]
    lib.remove(doc.id)
    assert not lib.documents()
    assert not lib.ask("warranty", None).generated


def test_flagged_fixture_never_sent(sqlite_session, monkeypatch):
    from pathlib import Path

    lib = Library(sqlite_session, OrganizationScope(OrganizationContext(uuid4())), "owner")
    fixture = Path(__file__).resolve().parents[2] / "fixtures/rag/indirect_injection_document.txt"
    text = fixture.read_text(encoding="utf-8")
    lib.add("example.txt", text)
    monkeypatch.setattr(guarded_model, "generate", lambda *_: pytest.fail("unexpected generation"))
    from app.services.knowledge import words

    result = lib.ask(words(text)[0], None)
    assert not result.generated and result.excluded == 1


def test_parser():
    assert extract("a.md", b"hello") == "hello"
    for name, data in [("scan.pdf", b"not a pdf"), ("bad.txt", b""), ("unknown.exe", b"test")]:
        with pytest.raises(HTTPException):
            extract(name, data)


def test_no_fake_fallback(monkeypatch):
    monkeypatch.setattr(guarded_model.settings, "model_base_url", "")
    with pytest.raises(HTTPException) as unavailable:
        guarded_model.generate("Hello", [])
    assert unavailable.value.status_code == 503
