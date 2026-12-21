"""Smoke test proving the workers package is importable and CI can discover it.

AG-T002 scope: prove lint/type/test tooling reaches this package. The real Arq job
definitions land in later phases (AG-T090+ background jobs per module) per
PROJECT_PLAN.md and ADR-0005.
"""

import importlib


def test_worker_module_imports() -> None:
    module = importlib.import_module("worker")
    assert hasattr(module, "client")
