#!/usr/bin/env sh
# Local equivalent of the CI pipeline (.github/workflows/ci.yml). Run this before every PR.
set -eu

python scripts/check_structure.py

for svc in backend gateway workers; do
  echo "== $svc: ruff lint =="
  ruff check "$svc"
  echo "== $svc: ruff format check =="
  ruff format --check "$svc"
  echo "== $svc: mypy =="
  mypy "$svc"
  echo "== $svc: pytest =="
  (cd "$svc" && pytest -q)
done

echo "== migrations: ruff lint =="
ruff check database/migrations/env.py tests/integration/test_migrations.py tests/integration/test_compose_stack.py
echo "== migrations: ruff format check =="
ruff format --check database/migrations/env.py tests/integration/test_migrations.py tests/integration/test_compose_stack.py
echo "== migrations: mypy =="
mypy database/migrations/env.py tests/integration/test_migrations.py tests/integration/test_compose_stack.py
echo "== migrations: pytest (empty + populated upgrade/downgrade) =="
pytest -q tests/integration/test_migrations.py tests/integration/test_compose_stack.py

echo "== observability: ruff lint =="
ruff check tests/integration/test_observability_trace.py
echo "== observability: ruff format check =="
ruff format --check tests/integration/test_observability_trace.py
echo "== observability: mypy =="
mypy tests/integration/test_observability_trace.py
echo "== observability: pytest (trace spanning API -> worker fixture) =="
pytest -q tests/integration/test_observability_trace.py

echo "== gateway-trace-propagation: ruff lint =="
ruff check tests/integration/test_gateway_trace_propagation.py
echo "== gateway-trace-propagation: ruff format check =="
ruff format --check tests/integration/test_gateway_trace_propagation.py
echo "== gateway-trace-propagation: mypy =="
mypy tests/integration/test_gateway_trace_propagation.py
echo "== gateway-trace-propagation: pytest (trace spanning gateway -> API -> worker -> evidence) =="
pytest -q tests/integration/test_gateway_trace_propagation.py

echo "== gateway-recovery: ruff lint =="
ruff check tests/integration/test_gateway_recovery.py scripts/bench_gateway_proxy.py
echo "== gateway-recovery: ruff format check =="
ruff format --check tests/integration/test_gateway_recovery.py scripts/bench_gateway_proxy.py
echo "== gateway-recovery: mypy =="
mypy tests/integration/test_gateway_recovery.py scripts/bench_gateway_proxy.py
echo "== gateway-recovery: pytest (outbox survives a simulated process restart) =="
pytest -q tests/integration/test_gateway_recovery.py

echo "== integration-profile: ruff lint =="
ruff check tests/integration/test_postgres_integration.py tests/integration/test_object_storage_real_server.py tests/integration/test_keycloak_oidc.py tests/integration/test_organization_isolation_postgres.py tests/integration/test_fault_injection.py tests/integration/test_backup_restore.py scripts/backup_object_store.py scripts/restore_object_store.py tests/integration/test_seed_acceptance_environment.py scripts/seed_acceptance_environment.py tests/integration/test_rag_provenance_evidence_demo.py tests/integration/test_final_acceptance_checklist.py
echo "== integration-profile: ruff format check =="
ruff format --check tests/integration/test_postgres_integration.py tests/integration/test_object_storage_real_server.py tests/integration/test_keycloak_oidc.py tests/integration/test_organization_isolation_postgres.py tests/integration/test_fault_injection.py tests/integration/test_backup_restore.py scripts/backup_object_store.py scripts/restore_object_store.py tests/integration/test_seed_acceptance_environment.py scripts/seed_acceptance_environment.py tests/integration/test_rag_provenance_evidence_demo.py tests/integration/test_final_acceptance_checklist.py
echo "== integration-profile: mypy =="
mypy tests/integration/test_postgres_integration.py tests/integration/test_object_storage_real_server.py tests/integration/test_keycloak_oidc.py tests/integration/test_organization_isolation_postgres.py tests/integration/test_fault_injection.py tests/integration/test_backup_restore.py scripts/backup_object_store.py scripts/restore_object_store.py tests/integration/test_seed_acceptance_environment.py scripts/seed_acceptance_environment.py tests/integration/test_rag_provenance_evidence_demo.py tests/integration/test_final_acceptance_checklist.py
echo "== integration-profile: pytest (real Postgres/object-storage/OIDC - skips gracefully with"
echo "   a 'docker compose up -d ...' hint per-file if that service isn't reachable) =="
pytest -q tests/integration/test_postgres_integration.py tests/integration/test_object_storage_real_server.py tests/integration/test_keycloak_oidc.py tests/integration/test_organization_isolation_postgres.py tests/integration/test_fault_injection.py tests/integration/test_backup_restore.py tests/integration/test_seed_acceptance_environment.py tests/integration/test_rag_provenance_evidence_demo.py tests/integration/test_final_acceptance_checklist.py

echo "== k8s-manifests: ruff lint =="
ruff check deployments/k8s/validate_manifests.py
echo "== k8s-manifests: ruff format check =="
ruff format --check deployments/k8s/validate_manifests.py
echo "== k8s-manifests: mypy =="
mypy deployments/k8s/validate_manifests.py
echo "== k8s-manifests: validate (needs network access to raw.githubusercontent.com for the"
echo "   real k8s JSON Schemas - see that script's own docstring) =="
python deployments/k8s/validate_manifests.py

echo "== frontend: lint =="
(cd frontend && npm run lint)
echo "== frontend: typecheck =="
(cd frontend && npm run typecheck)
echo "== frontend: test =="
(cd frontend && npm run test)
echo "== frontend: build =="
(cd frontend && npm run build)

echo "ALL QUALITY CHECKS PASSED"
