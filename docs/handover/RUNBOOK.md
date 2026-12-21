> Historical engineering notes. See the [current project report](../../output/pdf/AgentGuard-product-report.pdf) for the local AI build, tested scope and outstanding work.

# AgentGuard — Runbook

Audience: whoever is on call for an AgentGuard deployment.

## 1. Health checks

| Service | Endpoint | Healthy response |
|---|---|---|
| Backend | `GET /health/live` | `{"status": "ok"}` |
| Backend | `GET /health/ready` | `{"status": "ready", "environment": ..., "sandbox_actions_enabled": ...}` |
| Gateway | `GET /health/live` | `{"status": "ok"}` |
| Gateway | `GET /health/ready` | `{"status": "ready", ...}` |
| Worker | Redis key `agentguard:starter:worker:last_seen` | A recent Unix timestamp, refreshed every 15s |

`GET /metrics` on both backend and gateway exposes Prometheus-format metrics (request counts,
latency histograms, and module-specific counters).

## 2. Postgres will not accept connections

Symptom: `tests/integration/*` skip with "no Postgres reachable," or the backend/gateway fail to
start with a connection error.

```sh
pg_isready -h localhost -p 5432          # confirm it's actually down
pg_lsclusters                            # (bare-metal/dev-container only) shows cluster state
sudo service postgresql start            # or: service postgresql start
pg_isready -h localhost -p 5432          # confirm it recovered
```

In the docker-compose stack, `docker compose up -d --wait postgres` waits for the container's own
health check instead.

## 3. A migration needs to be rolled back

```sh
cd backend
alembic downgrade -1        # one step back
alembic current             # confirm
alembic upgrade head        # roll forward again once fixed
```

Always test a downgrade against a *copy* of production data first if the migration ever ran against
real data with real rows in the affected tables - `MIGRATIONS.md` documents which migrations
included a populated-table backfill (e.g. `ac7769685b25`'s `required_approvals`/`expires_at`
`server_default` additions) and were verified against a populated table specifically for that
reason.

## 4. Backup and restore

`scripts/backup_object_store.py` / `scripts/restore_object_store.py` plus a direct `pg_dump -Fc` /
`pg_restore --clean --if-exists` pair are the real, demonstrated backup/restore path
(`docs/evidence/ag_t092_backup_restore_report.md` has the full real trace and a measured RTO). On Windows, run `scripts/backup_local.ps1 -Destination <backup-directory>` for one snapshot. Add `-RegisterDaily` to register a daily 02:00 local-time task under the current user after choosing a destination. Docker Desktop and the project services must be available at backup time. An absent evidence bucket or failed database dump fails the batch. Only batches that completed both steps constitute backups. The project does not automatically register a Windows task.

## 5. An MCP server's trust was unexpectedly downgraded

This is usually *working as intended*, not an incident: `POST /tool-authorization/change-alert`
downgrades trust automatically when a tool's schema/description fingerprint changes unexpectedly
(AG-T052-T053). Check:

```sh
curl -s -H "Authorization: Bearer $TOKEN" \
  "$API/api/v1/registry/mcp-servers/$SERVER_ID/history"   # RegistryChangeEvent audit trail -
                                                            # who/when/what changed
```

If the schema change was legitimate (an intentional tool update), an admin re-approves the server
via `PATCH /api/v1/registry/mcp-servers/{id}` with `trust_state: trusted` - any state can move back
to `trusted` except `revoked`, which is terminal by design (`app.domain.mcp_trust.transitions`).

## 6. An approval request is stuck / expired unexpectedly

`ApprovalRequest.expires_at` is set at creation time (`DEFAULT_APPROVAL_TTL`,
`app.domain.approval.dual_control`); any list/get/approve/deny call sweeps a timed-out `pending`
request to `expired` lazily, not on a schedule. If a request expired before anyone could act on it,
the requester must submit a fresh one (`POST /approvals`) - there is no "extend the deadline" or
"un-expire" operation by design (an expired decision window should never be silently reopened).

## 7. The k8s-manifests CI job fails with a 403 from `raw.githubusercontent.com`

`deployments/k8s/validate_manifests.py` fetches the real upstream Kubernetes JSON Schemas from
`raw.githubusercontent.com` to validate the manifests against, since no `kubectl`/`kind`/`kubeval`
is available in this project's CI/dev sandboxes. If that host is unreachable (a network-policy
change, not a code defect - confirmed during this project's own AG-T091-T095 batch), the job fails
at that one step; every other quality-gate check still runs and reports independently. This is an
environmental/network dependency of the validator, not a manifest defect - re-run once network
access is restored, or run the validator from an environment with it.

## 8. Full local quality gate

```sh
./scripts/run_quality_checks.sh
```

Mirrors `.github/workflows/ci.yml` exactly; see `TEST_REPORT.md` for a current real run's counts.
