#!/usr/bin/env python3
"""AG-T091 evidence: real Kubernetes manifest validation.

This sandbox has no `kubectl`, `kind`, `k3s`, `minikube`, `kubeconform`,
`kubeval`, or `helm`/`kustomize` binary available (confirmed via `which`),
and `dl.k8s.io`/`storage.googleapis.com` (where `kubectl` release binaries
are hosted) are blocked by this environment's egress proxy allowlist - the
same class of constraint documented in AG-T084/AG-T087/AG-T088/AG-T090's
evidence. `raw.githubusercontent.com` *is* reachable, so this script
substitutes real, schema-level validation: it downloads the official
Kubernetes OpenAPI-derived JSON Schemas (the same schema family
`kubeconform`/`kubeval` validate against, from
https://github.com/yannh/kubernetes-json-schema) for every `kind`/
`apiVersion` used in this manifest set, and validates each YAML document
against its matching schema with the `jsonschema` library - real structural
validation (required fields, types, enums, no unknown fields under
`additionalProperties: false`), not merely "is this valid YAML."

It also does one thing no schema-only validator can: cross-checks that
every environment variable each service's real, running `Settings` class
(`backend/app/core/config.py`, `gateway/app/core/config.py`,
`workers/settings.py`) actually reads is supplied by either
`configmap.yaml` or `secret.example.yaml` - the "does this manifest set
actually supply what the application needs to start" check, which is what
AG-T090's own start-proof tests proved these services need. Between the
two, this is a stronger claim than "the YAML is well-formed" without
requiring a live cluster.

Run: `python deployments/k8s/validate_manifests.py`
"""

from __future__ import annotations

import json
import subprocess
import sys
import urllib.request
from pathlib import Path

import yaml
from jsonschema import Draft7Validator

_K8S_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _K8S_DIR.parents[1]
_SCHEMA_BASE = "https://raw.githubusercontent.com/yannh/kubernetes-json-schema/master/v1.30.0-standalone-strict"

# (kind, apiVersion) -> schema filename, following yannh/kubernetes-json-schema's
# `<kind>-<group>-<version>[-strict].json` naming convention.
_SCHEMA_FOR: dict[tuple[str, str], str] = {
    ("Namespace", "v1"): "namespace-v1.json",
    ("ConfigMap", "v1"): "configmap-v1.json",
    ("Secret", "v1"): "secret-v1.json",
    ("Service", "v1"): "service-v1.json",
    ("PersistentVolumeClaim", "v1"): "persistentvolumeclaim-v1.json",
    ("Deployment", "apps/v1"): "deployment-apps-v1.json",
    ("StatefulSet", "apps/v1"): "statefulset-apps-v1.json",
    ("HorizontalPodAutoscaler", "autoscaling/v2"): "horizontalpodautoscaler-autoscaling-v2.json",
}

_MANIFEST_FILES = [
    "namespace.yaml",
    "configmap.yaml",
    "secret.example.yaml",
    "postgres.yaml",
    "redis.yaml",
    "minio.yaml",
    "keycloak.yaml",
    "backend.yaml",
    "gateway.yaml",
    "worker.yaml",
    "frontend.yaml",
]


def _fetch_schema(filename: str) -> dict[str, object]:
    url = f"{_SCHEMA_BASE}/{filename}"
    with urllib.request.urlopen(url, timeout=15) as response:  # noqa: S310 - fixed, trusted host
        data: dict[str, object] = yaml.safe_load(response.read())
    return data


def validate_schemas() -> list[str]:
    errors: list[str] = []
    schema_cache: dict[str, dict[str, object]] = {}
    documents_checked = 0

    for filename in _MANIFEST_FILES:
        path = _K8S_DIR / filename
        text = path.read_text()
        for doc in yaml.safe_load_all(text):
            if doc is None:
                continue
            kind = doc.get("kind")
            api_version = doc.get("apiVersion")
            key = (kind, api_version)
            schema_filename = _SCHEMA_FOR.get(key)
            if schema_filename is None:
                errors.append(
                    f"{filename}: no schema mapped for kind={kind} apiVersion={api_version}"
                )
                continue
            if schema_filename not in schema_cache:
                schema_cache[schema_filename] = _fetch_schema(schema_filename)
            validator = Draft7Validator(schema_cache[schema_filename])
            doc_errors = sorted(validator.iter_errors(doc), key=lambda e: list(e.path))
            documents_checked += 1
            name = doc.get("metadata", {}).get("name", "<unnamed>")
            if doc_errors:
                for err in doc_errors:
                    loc = "/".join(str(p) for p in err.path) or "<root>"
                    errors.append(f"{filename} ({kind} {name}) at {loc}: {err.message}")
            else:
                print(f"OK   {filename:24s} {kind:24s} {name}")

    print(f"\n{documents_checked} manifest documents checked against real Kubernetes JSON Schemas.")
    return errors


def _configured_keys() -> set[str]:
    keys: set[str] = set()
    for filename in ("configmap.yaml", "secret.example.yaml"):
        for doc in yaml.safe_load_all((_K8S_DIR / filename).read_text()):
            if doc is None:
                continue
            keys.update((doc.get("data") or {}).keys())
            keys.update((doc.get("stringData") or {}).keys())
    return keys


_SETTINGS_FIELD_PROBE = """
import importlib, json, sys
sys.path.insert(0, {service_root!r})
module = importlib.import_module({module_name!r})
print(json.dumps(sorted(type(module.settings).model_fields)))
"""


def _settings_field_names(service_root: Path, module_name: str) -> list[str]:
    """Runs a one-line probe in a **fresh subprocess** to read a service's
    real `Settings` field names. Not just defensive hygiene: backend,
    gateway, and workers each define their own top-level `app`/`settings`
    module, so importing more than one of them in the *same* process risks
    silently resolving the wrong one via whichever is first on `sys.path` -
    exactly the bug an earlier draft of this script had (it imported
    gateway's `Settings` while labeling the result "backend", because all
    three service roots were on `sys.path` at once and import order put
    gateway first). A subprocess per service is the only way to guarantee
    each one only ever sees its own `app`/`settings` module."""
    script = _SETTINGS_FIELD_PROBE.format(service_root=str(service_root), module_name=module_name)
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        check=True,
        cwd=str(service_root),
    )
    fields: list[str] = json.loads(result.stdout)
    return fields


def validate_settings_coverage() -> list[str]:
    """Cross-checks every real Settings field against the manifests' env
    keys. Infra-only keys (consumed by the postgres/minio/keycloak
    containers directly, not by AgentGuard's own Settings classes) are
    listed explicitly since they're not discoverable from Settings."""
    errors: list[str] = []
    configured = _configured_keys()
    infra_only_keys = {
        "POSTGRES_PASSWORD",
        "MINIO_ROOT_USER",
        "MINIO_ROOT_PASSWORD",
        "KC_BOOTSTRAP_ADMIN_USERNAME",
        "KC_BOOTSTRAP_ADMIN_PASSWORD",
    }

    for service, service_dir, module_name in (
        ("backend", _REPO_ROOT / "backend", "app.core.config"),
        ("gateway", _REPO_ROOT / "gateway", "app.core.config"),
        ("workers", _REPO_ROOT / "workers", "settings"),
    ):
        field_names = _settings_field_names(service_dir, module_name)
        for field_name in field_names:
            env_key = field_name.upper()
            if env_key not in configured and env_key not in infra_only_keys:
                errors.append(
                    f"{service}: Settings field '{field_name}' has no {env_key} in the manifests"
                )

    print(
        f"Settings field coverage checked for backend, gateway, workers "
        f"against {len(configured)} configured keys."
    )
    return errors


def main() -> int:
    schema_errors = validate_schemas()
    settings_errors = validate_settings_coverage()
    all_errors = schema_errors + settings_errors

    if all_errors:
        print(f"\n{len(all_errors)} FAILURE(S):")
        for err in all_errors:
            print(f"  - {err}")
        return 1

    print("\nALL MANIFESTS VALID (schema) AND SETTINGS-COMPLETE (env coverage).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
