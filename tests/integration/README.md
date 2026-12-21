PostgreSQL/Redis/object-store/OIDC/gateway/connector integration tests.

- `test_migrations.py` (AG-T008) - Alembic revision history, empty +
  populated upgrade/downgrade, against a throwaway SQLite database.
- `test_observability_trace.py` (AG-T010) - a trace_id/correlation_id
  spanning the API and a worker job.
- `test_gateway_trace_propagation.py` (AG-T025) - the same, extended
  through the gateway as the first hop.
- `test_gateway_recovery.py` (AG-T034) - authoritative gateway state
  survives a simulated process restart.
- `test_postgres_integration.py` (AG-T084) - the same Alembic revision
  history, plus a real service (`policy_admin_service`) round trip,
  against a real, running PostgreSQL 16 (ADR-0004's actual production
  target) rather than SQLite.
- `test_object_storage_real_server.py` (AG-T084) - `app.core.object_
  storage` against a real S3-protocol HTTP server (`moto[server]`'s
  `ThreadedMotoServer`), not `mock_aws`'s in-process request interception -
  a real socket, real wire format, standing in for MinIO/S3.
- `test_keycloak_oidc.py` (AG-T084) - `app.security.oidc.verify_token`
  against a real Keycloak with the `agentguard-dev` realm imported
  (`deployments/keycloak/agentguard-dev-realm.json`), proving real OIDC
  discovery, JWKS fetch, and RS256 verification, not the monkeypatched
  fake JWKS client `backend/tests/test_security_oidc.py` uses for its own
  (already thorough) unit-level positive/negative coverage.

`test_postgres_integration.py`, `test_object_storage_real_server.py` and
`test_keycloak_oidc.py` need a real dependency up - `docker compose up -d
postgres minio keycloak` (this repo's `docker-compose.yml`) - and skip
with a clear message (naming that exact command) rather than failing when
it isn't. CI's `integration-profile` job (`.github/workflows/ci.yml`)
starts these before running them; `scripts/run_quality_checks.sh` runs
them unconditionally and relies on the same skip behavior locally.
