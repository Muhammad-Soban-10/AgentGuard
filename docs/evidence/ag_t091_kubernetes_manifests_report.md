# AG-T091 — Kubernetes-ready manifests report

Task: "Create Kubernetes-ready manifests - Deployments/services/config/secrets refs, probes,
resources and worker scaling." Required evidence: "Manifest validation and test deployment."

## What was built

New directory `deployments/k8s/` (11 manifest files + a validator + a README), mirroring
`docker-compose.yml`'s exact topology so the two stay in sync as one source of truth for "what
AgentGuard's stack looks like":

| File | Kind(s) | Covers |
|---|---|---|
| `namespace.yaml` | Namespace | the `agentguard` namespace |
| `configmap.yaml` | ConfigMap | every non-secret setting, mirroring `.env.example` |
| `secret.example.yaml` | Secret (template) | every secret-bearing setting - **placeholder values only**, never real secrets |
| `postgres.yaml` | StatefulSet, Service | same `postgres:16-alpine` image/credentials as docker-compose |
| `redis.yaml` | Deployment, PVC, Service | same `redis:7-alpine` image |
| `minio.yaml` | Deployment, PVC, Service | same `minio/minio:latest` image and `/minio/health/live` healthcheck |
| `keycloak.yaml` | Deployment, Service | same `quay.io/keycloak/keycloak:26.0` image, realm import via a generated ConfigMap |
| `backend.yaml` | Deployment, Service | AG-T090's hardened backend image |
| `gateway.yaml` | Deployment, Service | AG-T090's hardened gateway image |
| `worker.yaml` | Deployment, HorizontalPodAutoscaler | AG-T090's hardened worker image + CPU-based scaling |
| `frontend.yaml` | Deployment, Service | AG-T090's hardened frontend production (nginx) image |
| `kustomization.yaml` | Kustomization | ties everything together; generates the Keycloak realm ConfigMap directly from `deployments/keycloak/agentguard-dev-realm.json` |

**Probes**: every AgentGuard service's readiness/liveness probe targets the same real endpoints
AG-T090 already proved work - `/health/live` + `/health/ready` for backend/gateway (8000/8010), a
real HTTP root check for the frontend's nginx (8080), and an exec probe running the exact command
`workers/Dockerfile`'s own `HEALTHCHECK` runs (`workers/healthcheck.py`, which reads the worker's
real Redis heartbeat key rather than a separate probe-only check - see that file's docstring).
Infra services get probes matching docker-compose's own healthchecks (`pg_isready`, `redis-cli
ping`, MinIO's `/minio/health/live`, Keycloak's `/health/ready` on its management port).

**Resources**: every container declares CPU/memory requests and limits - conservative starting
points sized for a small deployment, documented as such rather than presented as tuned production
figures.

**Secrets**: `secret.example.yaml` is a template only (the same "change-me" placeholder values
`.env.example`/`docker-compose.yml` already use for local dev), gitignored once copied to the real
`secret.yaml` an operator fills in - the same convention this repo already uses for `.env`/
`.env.example`. `configmap.yaml` deliberately ships with `APP_ENV=production`, so applying the
example secrets as-is against a real cluster fails closed (backend's own
`_reject_placeholder_secrets_outside_development` validator refuses to start) rather than silently
running with dev-grade secrets - a safety property inherited from AG-T004's existing validation,
not new to this task.

**Worker scaling**: a `HorizontalPodAutoscaler` on the worker Deployment, CPU-based (70% target,
1-5 replicas) - the honest default achievable without extra cluster components, since
`workers/worker.py` remains a heartbeat/tracing skeleton (ADR-0005 is still "future work" here, per
this session's earlier architecture review) with no real queue-depth metric to scale on yet. Noted
in `deployments/k8s/README.md` as a named follow-up (a queue-depth-based autoscaler like KEDA would
be the better real-world choice once real jobs exist), not silently left unscaled.

## Sandbox constraint and the substitution it required

This sandbox has no `kubectl`, `kind`, `k3s`, `minikube`, `kubeconform`, `kubeval`, or `helm`/
`kustomize` binary installed, and cannot reach `dl.k8s.io` or `storage.googleapis.com` (where
`kubectl` release binaries are distributed - confirmed via a 403 through the egress proxy), so there
is no cluster to deploy to and no way to install one - the same class of constraint as AG-T084/
AG-T087/AG-T088/AG-T090's Docker-registry blocks, just for Kubernetes tooling instead of Docker
Hub. `raw.githubusercontent.com` **is** reachable, though, so the substitution:

- **"Manifest validation"** → new `deployments/k8s/validate_manifests.py` downloads the official
  Kubernetes OpenAPI-derived JSON Schemas (the same schema family `kubeconform`/`kubeval` validate
  against, from the `yannh/kubernetes-json-schema` project) for every `kind`/`apiVersion` this
  manifest set uses, and validates each of the 21 YAML documents against its matching schema with
  the real `jsonschema` library - genuine structural validation (required fields, types, enums,
  unknown-field rejection), not merely "is this valid YAML."
- **"Test deployment"** → two things, since a live rollout proof wasn't possible: (1) cross-
  referencing AG-T090's own "start proof" evidence, which already ran each service's real container
  command against its exact locked dependency set and confirmed it responds correctly on the exact
  ports/paths these manifests' probes target; (2) a new check no schema validator can do -
  `validate_manifests.py` also cross-checks that every environment variable each service's real,
  running `Settings` class (`backend/app/core/config.py`, `gateway/app/core/config.py`,
  `workers/settings.py`) actually reads has a matching key in `configmap.yaml`/`secret.example.yaml`,
  proving the manifests would actually supply what AG-T090 already proved each service needs to
  reach a running state - not just that the YAML parses.

## A real bug caught and fixed in the validator itself before trusting its output

The first draft of `validate_settings_coverage()` put all three services' root directories on
`sys.path` at once and then imported each service's `app.core.config`/`settings` module in the same
process. Because `backend`, `gateway`, and `workers` all define their own top-level `app` package
(a pre-existing, intentional separation - each is a separately deployable process per ADR-0002), the
import for "backend" actually resolved to whichever service's `app` package came first on
`sys.path` - silently validating **gateway's** `Settings` fields while labeling every result
"backend." This was caught by inspecting the script's own output rather than by an external check:
removing `DATABASE_URL` from `configmap.yaml` as a deliberate negative test produced **zero**
failures, which is what exposed the bug (a genuine gap should have failed). Fixed by running each
service's field-name probe in its own **fresh subprocess** (`_settings_field_names`), which
guarantees each one only ever sees its own `app`/`settings` module - the same isolation discipline
`tests/integration/test_fault_injection.py` and this session's earlier work already use for the same
reason. Verified after the fix: the same negative test (removing `DATABASE_URL`) now correctly fails
with `backend: Settings field 'database_url' has no DATABASE_URL in the manifests`, and a second
negative test (corrupting `backend.yaml`'s `replicas` field to a non-integer) correctly fails schema
validation with `'not-a-number' is not of type 'integer', 'null'` - both restored and re-verified
clean afterward.

## Results actually run this session

- `python deployments/k8s/validate_manifests.py` — **21/21 manifest documents pass** real Kubernetes
  JSON Schema validation; Settings-field coverage check passes for backend, gateway, and workers
  against the 31 keys `configmap.yaml`/`secret.example.yaml` declare.
- Two deliberate negative tests (a missing ConfigMap key; a schema-invalid field type), both caught
  correctly by the fixed validator, both restored and re-verified clean.
- `ruff check`/`ruff format --check`/`mypy` clean on `validate_manifests.py`.
- `scripts/check_structure.py` — still passes with the new `deployments/k8s/` directory present.
- Wired `validate_manifests.py` into `scripts/run_quality_checks.sh` and a new `k8s-manifests` job
  in `.github/workflows/ci.yml`, so this validation runs on every future change rather than only
  once in this session.

## Honest limitations

No live cluster rollout was possible in this sandbox (no cluster tooling installable at all, not
even a client-side-only one). The container images this manifest set references
(`agentguard/<service>:latest`) are placeholders - they were never built or pushed anywhere from
this sandbox (the same Docker Hub registry block that affected AG-T090), so an operator must build
and push AG-T090's Dockerfiles to a real registry and update the `image:` fields before these
manifests can actually be applied to a cluster. The `HorizontalPodAutoscaler`'s CPU-based scaling is
a placeholder for real queue-depth-based scaling once background jobs exist (ADR-0005 still unwired)
- documented as a named follow-up in `deployments/k8s/README.md`, not presented as the ideal
long-term signal.

## Verdict

Every element the task names - Deployments, Services, ConfigMap/Secret references, readiness/
liveness probes, resource requests/limits, and worker scaling - is present and validated against
real Kubernetes schemas, with a Settings-field-coverage check going a step further than schema
validation alone. A genuine bug in the validator's own service-isolation logic was found (via a
deliberate negative test, not by luck) and fixed before any of its "passing" output was trusted as
evidence.
