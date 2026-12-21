#!/usr/bin/env python3
"""Generate the release artifacts spec §11.5 and §12.5 require.

> "Release artifacts include SBOM, checksums, configuration reference and
>  known limitations." (§11.5)
> "Build artifacts: Versioned frontend/API/worker images, checksums and
>  SBOM." (§12.5)

Three outputs, written to `dist/release/`:

- **`sbom.spdx.json`** - an SPDX 2.3 document listing every locked Python and
  npm dependency, generated from the lock files rather than from an
  environment, so the SBOM describes what a reproducible install *will*
  contain rather than what one machine happened to have.
- **`checksums.sha256`** - SHA-256 of every release-relevant file, in the
  standard `sha256sum -c` format so verification needs no bespoke tool.
- **`release-manifest.json`** - the machine-readable counterpart to
  `docs/handover/RELEASE_MANIFEST.md`: version, component versions, schema
  versions, and the SBOM's own digest.

Deliberately dependency-free (standard library only): a tool that generates
a supply-chain attestation should not itself add supply-chain surface.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = REPO_ROOT / "dist" / "release"

#: Everything that materially defines a release. A file outside this set does
#: not change what is deployed (docs, tests, fixtures) and is excluded so the
#: checksum list stays reviewable.
RELEASE_GLOBS = (
    "backend/app/**/*.py",
    "gateway/app/**/*.py",
    "workers/*.py",
    "database/migrations/**/*.py",
    "frontend/src/**/*.ts",
    "frontend/src/**/*.tsx",
    "frontend/src/**/*.css",
    "deployments/k8s/*.yaml",
    "docker-compose.yml",
    "project-manifest.yaml",
    "*/Dockerfile",
    "*/requirements.txt",
    "*/requirements-lock.txt",
    "frontend/package.json",
    "frontend/package-lock.json",
)

#: `requirements-lock.txt` lines look like `package==1.2.3`; anything else
#: (a comment, a hash annotation, an editable install) is not a component.
_PINNED = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)\s*==\s*([^\s;#]+)")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def python_components(root: Path) -> list[dict[str, str]]:
    """Every pinned Python dependency, from the lock files."""
    seen: dict[str, str] = {}
    for lock in sorted(root.glob("*/requirements-lock.txt")):
        for line in lock.read_text(encoding="utf-8").splitlines():
            match = _PINNED.match(line.strip())
            if match:
                seen[match.group(1).lower()] = match.group(2)
    return [
        {"name": name, "version": version, "ecosystem": "pypi"}
        for name, version in sorted(seen.items())
    ]


def npm_components(root: Path) -> list[dict[str, str]]:
    """Every resolved npm dependency, from `package-lock.json`."""
    lock_path = root / "frontend" / "package-lock.json"
    if not lock_path.exists():
        return []
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    components: list[dict[str, str]] = []
    for key, entry in sorted(lock.get("packages", {}).items()):
        if not key.startswith("node_modules/"):
            continue
        version = entry.get("version")
        if not version:
            continue
        components.append(
            {
                "name": key[len("node_modules/") :],
                "version": version,
                "ecosystem": "npm",
            }
        )
    return components


def _spdx_id(prefix: str, name: str, version: str) -> str:
    # SPDX ids allow only letters, digits, `.` and `-`.
    safe = re.sub(r"[^A-Za-z0-9.\-]", "-", f"{name}-{version}")
    return f"SPDXRef-{prefix}-{safe}"


def build_sbom(version: str, components: list[dict[str, str]]) -> dict[str, Any]:
    created = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    packages = [
        {
            "SPDXID": _spdx_id(component["ecosystem"], component["name"], component["version"]),
            "name": component["name"],
            "versionInfo": component["version"],
            "downloadLocation": "NOASSERTION",
            "filesAnalyzed": False,
            "licenseConcluded": "NOASSERTION",
            "licenseDeclared": "NOASSERTION",
            "supplier": "NOASSERTION",
            "externalRefs": [
                {
                    "referenceCategory": "PACKAGE-MANAGER",
                    "referenceType": "purl",
                    "referenceLocator": f"pkg:{component['ecosystem']}/"
                    f"{component['name']}@{component['version']}",
                }
            ],
        }
        for component in components
    ]
    return {
        "spdxVersion": "SPDX-2.3",
        "dataLicense": "CC0-1.0",
        "SPDXID": "SPDXRef-DOCUMENT",
        "name": f"agentguard-{version}",
        "documentNamespace": f"https://agentguard.invalid/spdx/agentguard-{version}-{created}",
        "creationInfo": {
            "created": created,
            "creators": ["Tool: agentguard-generate-release-artifacts"],
        },
        "packages": [
            {
                "SPDXID": "SPDXRef-Package-AgentGuard",
                "name": "AgentGuard",
                "versionInfo": version,
                "downloadLocation": "NOASSERTION",
                "filesAnalyzed": False,
                "licenseConcluded": "NOASSERTION",
                "licenseDeclared": "NOASSERTION",
                "supplier": "NOASSERTION",
            },
            *packages,
        ],
        "relationships": [
            {
                "spdxElementId": "SPDXRef-DOCUMENT",
                "relationshipType": "DESCRIBES",
                "relatedSpdxElement": "SPDXRef-Package-AgentGuard",
            },
            *(
                {
                    "spdxElementId": "SPDXRef-Package-AgentGuard",
                    "relationshipType": "DEPENDS_ON",
                    "relatedSpdxElement": package["SPDXID"],
                }
                for package in packages
            ),
        ],
    }


def release_files(root: Path) -> list[Path]:
    found: set[Path] = set()
    for pattern in RELEASE_GLOBS:
        for path in root.glob(pattern):
            if path.is_file() and "node_modules" not in path.parts:
                found.add(path)
    return sorted(found)


def project_version(root: Path) -> str:
    manifest = (root / "project-manifest.yaml").read_text(encoding="utf-8")
    match = re.search(r"^\s*version:\s*(\S+)", manifest, re.MULTILINE)
    return match.group(1) if match else "0.0.0"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--root", type=Path, default=REPO_ROOT)
    args = parser.parse_args()

    root: Path = args.root.resolve()
    output: Path = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)

    version = project_version(root)
    components = python_components(root) + npm_components(root)

    sbom_path = output / "sbom.spdx.json"
    sbom_path.write_text(
        json.dumps(build_sbom(version, components), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    files = release_files(root)
    checksums_path = output / "checksums.sha256"
    checksums_path.write_text(
        "".join(f"{sha256_file(path)}  {path.relative_to(root).as_posix()}\n" for path in files),
        encoding="utf-8",
    )

    manifest_path = output / "release-manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "project": "AgentGuard",
                "version": version,
                "generated_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "components": {
                    "python_packages": len([c for c in components if c["ecosystem"] == "pypi"]),
                    "npm_packages": len([c for c in components if c["ecosystem"] == "npm"]),
                },
                "contracts": {"events_schema_version": 1, "export_schema_version": 1},
                "artifacts": {
                    "sbom": {
                        "path": "sbom.spdx.json",
                        "sha256": sha256_file(sbom_path),
                        "format": "SPDX-2.3",
                    },
                    "checksums": {
                        "path": "checksums.sha256",
                        "sha256": sha256_file(checksums_path),
                        "file_count": len(files),
                    },
                },
            },
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )

    print(f"SBOM:      {sbom_path} ({len(components)} components)")
    print(f"Checksums: {checksums_path} ({len(files)} files)")
    print(f"Manifest:  {manifest_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
