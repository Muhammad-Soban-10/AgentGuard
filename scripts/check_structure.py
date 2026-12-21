import sys
from pathlib import Path

required = [
    "frontend",
    "backend",
    "gateway",
    "workers",
    "fixtures/ai-registry",
    "fixtures/rag",
    "fixtures/mcp",
    "fixtures/validation",
    "fixtures/policies",
    "database/migrations",
    "tests/unit",
    "tests/integration",
    "tests/contract",
    "tests/e2e",
    "deployments/keycloak",
    "docs",
    ".env.example",
    "docker-compose.yml",
    "project-manifest.yaml",
    "README.md",
]

root = Path(__file__).resolve().parents[1]
missing = [item for item in required if not (root / item).exists()]

if missing:
    print("STRUCTURE CHECK: FAIL")
    for item in missing:
        print(" - missing:", item)
    sys.exit(1)

print("STRUCTURE CHECK: PASS")
