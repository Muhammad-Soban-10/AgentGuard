#!/usr/bin/env python3
"""OpenAPI export freshness and backward-compatibility gate (spec §11.2).

> "OpenAPI and schema compatibility checks."  (§11.2)
> "OpenAPI 3.x is generated from backend schemas and exported with every
>  release."  (§5.4)
> "Breaking changes require a new major API version."  (§5.4)

Two checks, both of which can only be made by comparing the *running*
application against the *committed* export:

1. **Freshness.** `docs/handover/openapi.backend.json` and
   `openapi.gateway.json` are what an integrator builds against. If they no
   longer match what the application serves, the published contract is a
   lie - so a mismatch fails the build with the operations that differ, and
   `--write` regenerates them.

2. **Backward compatibility.** Within one API major version, removing a
   published operation, or adding a newly-required field to a *request*
   body, breaks existing callers. Those two changes fail; everything else
   passes, because additive change is exactly what a compatible release is
   allowed to make.

   Response schemas are deliberately excluded from the required-field check:
   a field becoming required in a response means the server now always sends
   it, which cannot break a caller that was already tolerating its absence.

Each service is exported in its own subprocess. `backend` and `gateway` both
ship a top-level package named `app`, so importing them into one interpreter
would return whichever was imported first - and silently compare the wrong
service against the gateway's contract.

Run `python scripts/check_openapi_contract.py --write` to update the exports
deliberately after an intended change.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
HANDOVER = REPO_ROOT / "docs" / "handover"

_EXPORT_SNIPPET = """
import json, sys
sys.path.insert(0, {root!r})
from app.main import app
json.dump(app.openapi(), sys.stdout)
"""


def load_app_schema(service: str) -> dict[str, Any]:
    """Generate one service's OpenAPI document in an isolated interpreter."""
    completed = subprocess.run(
        [sys.executable, "-c", _EXPORT_SNIPPET.format(root=str(REPO_ROOT / service))],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError(f"could not import the {service} app:\n{completed.stderr.strip()}")
    return json.loads(completed.stdout)


def operations(schema: dict[str, Any]) -> set[tuple[str, str]]:
    found: set[tuple[str, str]] = set()
    for path, path_item in schema.get("paths", {}).items():
        for method in path_item:
            if method.lower() in {"get", "post", "put", "patch", "delete"}:
                found.add((path, method.lower()))
    return found


def _schema_name(ref: str) -> str | None:
    prefix = "#/components/schemas/"
    return ref[len(prefix) :] if ref.startswith(prefix) else None


def _referenced_names(node: Any, into: set[str]) -> None:
    """Collect every `$ref`'d component schema name reachable from `node`."""
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str):
            name = _schema_name(ref)
            if name:
                into.add(name)
        for value in node.values():
            _referenced_names(value, into)
    elif isinstance(node, list):
        for value in node:
            _referenced_names(value, into)


def request_schema_names(schema: dict[str, Any]) -> set[str]:
    """Every component schema reachable from a request body, transitively.

    Only these matter for the required-field check: a request schema's
    required set is what the server enforces on input, so growing it rejects
    payloads that used to be accepted.
    """
    direct: set[str] = set()
    for path_item in schema.get("paths", {}).values():
        for method, operation in path_item.items():
            if method.lower() not in {"post", "put", "patch", "delete"}:
                continue
            if isinstance(operation, dict) and "requestBody" in operation:
                _referenced_names(operation["requestBody"], direct)

    # Walk nested references so a field's own object type is covered too.
    components = schema.get("components", {}).get("schemas", {})
    resolved: set[str] = set()
    pending = list(direct)
    while pending:
        name = pending.pop()
        if name in resolved or name not in components:
            continue
        resolved.add(name)
        nested: set[str] = set()
        _referenced_names(components[name], nested)
        pending.extend(nested - resolved)
    return resolved


def required_fields(schema: dict[str, Any], names: set[str]) -> dict[str, set[str]]:
    required: dict[str, set[str]] = {}
    for name, definition in schema.get("components", {}).get("schemas", {}).items():
        if name not in names:
            continue
        fields = definition.get("required")
        if isinstance(fields, list):
            required[name] = {str(field) for field in fields}
    return required


def check_service(service: str, export_name: str, write: bool) -> list[str]:
    export_path = HANDOVER / export_name
    current = load_app_schema(service)
    current_text = json.dumps(current, indent=2, sort_keys=True) + "\n"

    if write:
        export_path.write_text(current_text, encoding="utf-8")
        print(f"wrote {export_path.relative_to(REPO_ROOT)}")
        return []

    if not export_path.exists():
        return [f"{export_name} is missing; run this script with --write"]

    committed = json.loads(export_path.read_text(encoding="utf-8"))
    problems: list[str] = []

    # --- 1. freshness -------------------------------------------------------
    if json.dumps(committed, sort_keys=True) != json.dumps(current, sort_keys=True):
        added = sorted(operations(current) - operations(committed))
        removed = sorted(operations(committed) - operations(current))
        detail: list[str] = []
        if added:
            detail.append(
                f"{len(added)} operation(s) added, e.g. {added[0][1].upper()} {added[0][0]}"
            )
        if removed:
            detail.append(
                f"{len(removed)} operation(s) removed, e.g. {removed[0][1].upper()} {removed[0][0]}"
            )
        if not detail:
            detail.append("schema bodies differ (no operations added or removed)")
        problems.append(
            f"{export_name} is out of date with the running {service}: "
            + "; ".join(detail)
            + " - run `python scripts/check_openapi_contract.py --write`"
        )

    # --- 2. backward compatibility ------------------------------------------
    for path, method in sorted(operations(committed) - operations(current)):
        problems.append(
            f"BREAKING ({service}): {method.upper()} {path} was removed. "
            "Removing a published operation requires a new API major version (§5.4)."
        )

    committed_request_required = required_fields(committed, request_schema_names(committed))
    current_request_required = required_fields(current, request_schema_names(current))
    for name, fields in current_request_required.items():
        if name not in committed_request_required:
            continue  # a brand-new request schema cannot break an existing caller
        newly_required = fields - committed_request_required[name]
        if newly_required:
            problems.append(
                f"BREAKING ({service}): request schema {name} now requires "
                f"{', '.join(sorted(newly_required))}. Making an input field required "
                "rejects requests that were previously valid (§5.4)."
            )

    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--write",
        action="store_true",
        help="Regenerate the committed exports instead of checking them.",
    )
    args = parser.parse_args()

    problems: list[str] = []
    problems += check_service("backend", "openapi.backend.json", args.write)
    problems += check_service("gateway", "openapi.gateway.json", args.write)

    if problems:
        for problem in problems:
            print(f"error: {problem}", file=sys.stderr)
        return 1

    if not args.write:
        print("OpenAPI exports are current and backward compatible.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
