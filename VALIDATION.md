# Local validation record

This snapshot contains a working local demonstration. The results below cover selected checks. They do not certify production readiness or establish an accuracy rate.

| Check | Observed result | Scope |
| --- | ---: | --- |
| Backend | 71 passed | Staged source. Knowledge library, ingestion, permissions, trust, inspection API and service, acceptance cases |
| Gateway | 20 passed | Staged source. Proxy, buffered route contracts, service and hooks with fixture mode |
| Compose | 8 passed | Staged source. Configuration, migrations and dependency order |
| Frontend | 14 passed | Development checkout. Application and manual prompt inspector component tests |
| Structure and OpenAPI | Passed | Staged source. Required directories and backward-compatible API exports |
| Live user journey | Passed | Development Compose stack. Headless Edge at 1380 and 390 pixel widths. Temporary TXT and searchable PDF, correct 37-day answer, source passage and removal |
| Live gateway | Passed | Development Compose stack. Both prompt routes returned Tokyo for a question about Japan's capital |

Python tests reported a FastAPI/Starlette test-client deprecation warning. The full CI suite, hosted GitHub Actions, production load and a clean-machine installation have not been verified. The desktop and mobile images show a live test with synthetic data. No customer files or model weights are included.

## Repeat selected checks

With Python 3.12 and a virtual environment activated, run from the repository root.

```powershell
python -m pip install -r requirements-dev.txt -r backend/requirements.txt -r gateway/requirements.txt
python scripts/check_structure.py
python scripts/check_openapi_contract.py
python -m pytest -q tests/integration/test_compose_stack.py
Set-Location backend
python -m pytest -q tests/test_knowledge.py tests/test_rag_ingestion_service.py tests/test_retrieval_authorization.py tests/test_context_trust_scoring.py tests/test_prompt_rag_inspection_api.py tests/test_prompt_rag_inspection_service.py tests/test_prompt_rag_acceptance_corpus.py
Set-Location ../gateway
python -m pytest -q tests/test_proxy_endpoint.py tests/test_proxy_stream_endpoint.py tests/test_proxy_service.py tests/test_hooks.py
Set-Location ../frontend
npm ci
npm run typecheck
npm test -- src/App.test.tsx src/promptRagSecurity
Set-Location ..
```

With the local AI stack running, Node 22.12 or later, frontend dependencies installed and Edge available, run the synthetic browser check. It creates and then removes its own document. Audit records can remain in the local database.

```powershell
node scripts/verify_knowledge_ui.mjs
$env:AG_TEST_PDF = "1"
node scripts/verify_knowledge_ui.mjs
```

## GitHub Actions

[Repository checks](.github/workflows/checks.yml) runs the structure and Compose checks on pushes to `main`. [Full CI](.github/workflows/ci.yml) runs on pull requests and can be started manually from Actions. It includes integration, browser, image and dependency checks. A successful push check covers only the smaller suite.
