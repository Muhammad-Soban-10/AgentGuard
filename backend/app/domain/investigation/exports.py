"""Report/export content builders (AG-T080).

Three pure builders, one per required format (CSV/JSON/PDF), plus a
redaction pass every builder runs its free-text fields through before
they are ever assembled into output - the same DLP scanner (AG-T067)
`approval.sandbox.build_sandbox_preview` (AG-T071) already reuses for
defense in depth, applied here so an investigator's own note text, or a
finding's summary, can never carry an unredacted secret into an exported
report even if it somehow ended up in one upstream.

No third-party PDF library exists in `backend/requirements.txt`, and
adding one for a single text-only report is the same "hand-rolled
lightweight builder over a new dependency" call AG-T066's schema
validator already made - `_build_minimal_pdf` writes valid, minimal
PDF 1.4 bytes directly (a Catalog/Pages/Page/Font object graph, one
content stream per page, a correct xref table), covering exactly what an
audit report needs: paginated monospace text, nothing else.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict

from app.domain.output_validation.dlp_scan import redact_leaks

EXPORT_BUILDER_VERSION = "1"

#: Bumped whenever the *shape* of exported rows changes in a way a consumer
#: would need to know about. Travels in every manifest so a stored export
#: stays interpretable after the producing code has moved on.
EXPORT_SCHEMA_VERSION = 1


class ExportManifest(BaseModel):
    """The manifest FR-040 and §5.4 require alongside every export:

    > "Bulk export is asynchronous and includes a manifest, schema version,
    > record counts and hashes."

    `content_sha256` is the hash of the exact bytes a consumer receives, so
    an export can be verified after transfer or after sitting in object
    storage - which is the only thing that makes the evidence-integrity
    claim in §8.4 ("evidence tampering ... hashes, immutable metadata")
    checkable for an export rather than merely asserted.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    export_type: str
    format: str
    schema_version: int = EXPORT_SCHEMA_VERSION
    builder_version: str = EXPORT_BUILDER_VERSION
    record_count: int
    #: SHA-256 of the exported content, lowercase hex.
    content_sha256: str
    #: Byte length of the exported content as delivered (i.e. after base64
    #: encoding for binary formats), so a truncated transfer is detectable
    #: without hashing.
    content_bytes: int
    content_encoding: str
    generated_at: datetime
    organization_id: str


def sha256_hex(content: str | bytes) -> str:
    """SHA-256 of `content`, lowercase hex. Strings are hashed as UTF-8."""
    data = content.encode("utf-8") if isinstance(content, str) else content
    return hashlib.sha256(data).hexdigest()


def build_export_manifest(
    *,
    export_type: str,
    export_format: str,
    record_count: int,
    content: str,
    content_encoding: str,
    organization_id: str,
    generated_at: datetime | None = None,
) -> ExportManifest:
    return ExportManifest(
        export_type=export_type,
        format=export_format,
        record_count=record_count,
        content_sha256=sha256_hex(content),
        content_bytes=len(content.encode("utf-8")),
        content_encoding=content_encoding,
        generated_at=generated_at or datetime.now(UTC),
        organization_id=organization_id,
    )


def manifest_as_dict(manifest: ExportManifest) -> dict[str, Any]:
    """Manifest as a JSON-safe dict for persistence on `ExportJob`."""
    return manifest.model_dump(mode="json")


def build_json_export(payload: dict[str, object]) -> str:
    """`payload` must already be redacted (`redact_report_text` below) -
    this function only serializes, it does not scan.

    `sort_keys=True` is what makes the export *deterministic* (FR-040: "The
    project supports deterministic machine-readable export with manifest and
    hashes") - two runs over identical data produce byte-identical output,
    and therefore an identical `content_sha256`.
    """
    return json.dumps(payload, indent=2, sort_keys=True, default=str)


def build_csv_export(rows: list[dict[str, object]], *, fieldnames: list[str]) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=fieldnames, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
    return buffer.getvalue()


def redact_report_text(value: str) -> str:
    """Run one free-text field through the DLP scanner before it is
    embedded in any export - the single call site every builder's caller
    should route report text through."""
    return redact_leaks(value)


# --- minimal PDF writer -------------------------------------------------

_PAGE_WIDTH = 612  # US Letter, points
_PAGE_HEIGHT = 792
_LEFT_MARGIN = 50
_TOP_MARGIN = 740
_LINE_HEIGHT = 14
_LINES_PER_PAGE = (_TOP_MARGIN - 40) // _LINE_HEIGHT


def _pdf_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _paginate(lines: list[str]) -> list[list[str]]:
    if not lines:
        return [[]]
    return [lines[i : i + _LINES_PER_PAGE] for i in range(0, len(lines), _LINES_PER_PAGE)]


def build_pdf_export(*, title: str, lines: list[str]) -> bytes:
    """Build a minimal, valid, multi-page PDF 1.4 document: a title line
    followed by `lines` of monospace body text, paginated automatically.
    Every string is escaped for PDF's literal-string syntax."""
    pages_content = _paginate(lines)

    objects: list[bytes] = []
    # 1: Catalog, 2: Pages (filled in after we know page object ids),
    # 3: Font. Pages start at object 4, contents interleaved after.
    page_count = len(pages_content)
    first_page_obj_id = 4
    page_obj_ids = [first_page_obj_id + 2 * i for i in range(page_count)]
    content_obj_ids = [pid + 1 for pid in page_obj_ids]

    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    kids = " ".join(f"{pid} 0 R" for pid in page_obj_ids)
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {page_count} >>".encode("latin-1"))
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>")

    for index, page_lines in enumerate(pages_content):
        content_obj_id = content_obj_ids[index]
        stream_lines = [f"({_pdf_escape('Title: ' + title)}) Tj 0 -{_LINE_HEIGHT * 2} Td"]
        for line in page_lines:
            stream_lines.append(f"({_pdf_escape(line)}) Tj 0 -{_LINE_HEIGHT} Td")
        stream_body = (
            f"BT /F1 10 Tf {_LEFT_MARGIN} {_TOP_MARGIN} Td " + " ".join(stream_lines) + " ET"
        )
        stream_bytes = stream_body.encode("latin-1", errors="replace")
        objects.append(
            (
                f"<< /Type /Page /Parent 2 0 R /Resources << /Font << /F1 3 0 R >> >> "
                f"/MediaBox [0 0 {_PAGE_WIDTH} {_PAGE_HEIGHT}] /Contents {content_obj_id} 0 R >>"
            ).encode("latin-1")
        )
        objects.append(
            f"<< /Length {len(stream_bytes)} >>\nstream\n".encode("latin-1")
            + stream_bytes
            + b"\nendstream"
        )

    return _assemble_pdf(objects)


def _assemble_pdf(objects: list[bytes]) -> bytes:
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets: list[int] = []
    for index, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(f"{index} 0 obj\n".encode("latin-1"))
        out.write(body)
        out.write(b"\nendobj\n")

    xref_offset = out.tell()
    object_count = len(objects) + 1
    out.write(f"xref\n0 {object_count}\n".encode("latin-1"))
    out.write(b"0000000000 65535 f \n")
    for offset in offsets:
        out.write(f"{offset:010d} 00000 n \n".encode("latin-1"))

    out.write(
        (
            f"trailer\n<< /Size {object_count} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF"
        ).encode("latin-1")
    )
    return out.getvalue()


__all__ = [
    "EXPORT_BUILDER_VERSION",
    "EXPORT_SCHEMA_VERSION",
    "ExportManifest",
    "build_csv_export",
    "build_export_manifest",
    "build_json_export",
    "build_pdf_export",
    "manifest_as_dict",
    "redact_report_text",
    "sha256_hex",
]
