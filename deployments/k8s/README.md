# AgentGuard Kubernetes manifests (AG-T091)

Mirrors `docker-compose.yml`'s topology for a real cluster: `postgres`, `redis`, `minio`, and
`keycloak` self-hosted the same way docker-compose runs them (a real production deployment would
more commonly point at managed equivalents instead - see the comments in `postgres.yaml`/
`minio.yaml`), plus the four AgentGuard services themselves (`api`, `gateway`, `worker`,
`frontend`) built from the hardened, non-root, multi-stage Dockerfiles from AG-T090.

## Deploying

1. Build and push `backend/Dockerfile`, `gateway/Dockerfile`, `workers/Dockerfile`, and
   `frontend/Dockerfile` (its default/untargeted stage - not the `dev` target) to a registry this
   cluster can pull from, and update the `image:` field in `backend.yaml`/`gateway.yaml`/
   `worker.yaml`/`frontend.yaml` accordingly. This sandbox cannot build or push container images
   itself (Docker Hub registry access is blocked - see `docs/evidence/ag_t090_hardened_containers_report.md`),
   so the placeholder `agentguard/<service>:latest` values here are unverified beyond that they
   parse as valid image references.
2. Copy `secret.example.yaml` to `secret.yaml` and replace every value with a real, randomly
   generated secret - never apply the example values to a real cluster. `secret.yaml` is gitignored,
   the same convention `.env`/`.env.example` already use.
3. `kubectl apply -k deployments/k8s/` (uses `kustomization.yaml`, which also generates the
   `keycloak-realm-import` ConfigMap directly from `deployments/keycloak/agentguard-dev-realm.json`
   - one source of truth, not a second copy).

## Why `configmap.yaml` ships with `APP_ENV=production`

`backend/app/core/config.py`'s `_reject_placeholder_secrets_outside_development` validator (and the
gateway's equivalent) refuses to start the process if `APP_ENV` is `staging`/`production` and any
of `OBJECT_STORE_ACCESS_KEY`/`OBJECT_STORE_SECRET_KEY`/`SDK_REGISTRATION_SECRET`/a gateway client
secret is still a known placeholder value. Applying `secret.example.yaml` as-is against a real
cluster is meant to fail closed for exactly this reason - it's a safety net working as intended, not
a bug to work around.

## Validating

Run `python deployments/k8s/validate_manifests.py`. See that script's own docstring for the full
rationale; in short: this sandbox has no `kubectl`/`kind`/`k3s`/`minikube`/`kubeconform`/`kubeval`/
`helm` binary and cannot reach `dl.k8s.io` (where `kubectl` itself is distributed) - the script
substitutes real validation against the official Kubernetes JSON Schemas (the same family
`kubeconform` uses) fetched from the one relevant host this sandbox *can* reach
(`raw.githubusercontent.com`), plus a cross-check that every environment variable each service's
real `Settings` class actually reads has a corresponding key in `configmap.yaml`/`secret.example.yaml`.

## What "test deployment" means here

No Kubernetes cluster is reachable from this sandbox (no `kubectl`, no cluster tooling installable -
see above), so a live `kubectl apply` + rollout-status proof was not possible. In its place:
`docs/evidence/ag_t090_hardened_containers_report.md`'s "start proof" section already demonstrates
each service's real container `CMD` starting cleanly against its exact locked dependency set and
responding correctly on the same ports/health paths these manifests' probes target
(`backend`/`gateway`: `/health/live` + `/health/ready` on 8000/8010; `worker`:
`workers/healthcheck.py`'s real Redis-heartbeat read; `frontend`: the built static bundle served and
responding on its root path) - this task's own `validate_manifests.py` closes the remaining gap
between that evidence and these manifests specifically, by proving the manifests supply every
environment variable those services need to reach that same running state.

## Worker scaling

`worker.yaml`'s `HorizontalPodAutoscaler` scales on CPU utilization (70% target, 1-5 replicas) - the
honest default achievable without extra cluster components. `workers/worker.py` remains a
heartbeat/tracing skeleton rather than a real Arq job runner (ADR-0005 is still "future work" here,
per this session's earlier architecture review), so there is no real queue-depth metric to scale on
yet; once real jobs are wired in, a queue-depth-based autoscaler (e.g. KEDA watching the Redis/Arq
queue length) would be the more meaningful signal than CPU. Noted here as the real follow-up rather
than left unscaled or silently deferred.
