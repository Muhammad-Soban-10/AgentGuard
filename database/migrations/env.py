"""Alembic environment (AG-T008).

Reads DATABASE_URL from AgentGuard's own typed Settings
(backend/app/core/config.py, AG-T004) by default, so the database URL is
validated in exactly one place rather than duplicated into alembic.ini. A
caller that needs a different target (the migration test harness pointing
this at a throwaway SQLite database; see backend's models.py for why the
ORM models use dialect-portable types that make that possible) sets
`sqlalchemy.url` on the Alembic `Config` object before running commands,
which takes precedence over the Settings fallback below.
"""

from __future__ import annotations

import sys
from logging.config import fileConfig
from pathlib import Path

from alembic import context
from sqlalchemy import engine_from_config, pool

# database/migrations/env.py -> database/migrations -> database -> repo root.
# backend/ is a sibling of database/, not an ancestor, so it must be added to
# sys.path explicitly to import the app package (same pattern as backend's
# own conftest.py, for the same reason: pytest/alembic don't add it for us).
_REPO_ROOT = Path(__file__).resolve().parents[2]
_BACKEND_ROOT = _REPO_ROOT / "backend"
if str(_BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(_BACKEND_ROOT))

from app.core import models as _models  # noqa: E402,F401  (registers models on Base.metadata)
from app.core.config import settings  # noqa: E402
from app.core.db import Base  # noqa: E402
from app.domain import support_order as _support_order  # noqa: E402,F401
from app.domain.agent_sessions import models as _agent_sessions_models  # noqa: E402,F401
from app.domain.approval import models as _approval_models  # noqa: E402,F401
from app.domain.audit import models as _audit_models  # noqa: E402,F401
from app.domain.gateway_events import models as _gateway_event_models  # noqa: E402,F401
from app.domain.investigation import models as _investigation_models  # noqa: E402,F401
from app.domain.mcp_trust import models as _mcp_trust_models  # noqa: E402,F401
from app.domain.memory_security import models as _memory_security_models  # noqa: E402,F401
from app.domain.notifications import models as _notifications_models  # noqa: E402,F401
from app.domain.output_validation import models as _output_validation_models  # noqa: E402,F401
from app.domain.policy_admin import models as _policy_admin_models  # noqa: E402,F401
from app.domain.rag_ingestion import models as _rag_ingestion_models  # noqa: E402,F401
from app.domain.registry import models as _registry_models  # noqa: E402,F401
from app.domain.tool_authorization import models as _tool_authorization_models  # noqa: E402,F401

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

if not config.get_main_option("sqlalchemy.url"):
    config.set_main_option("sqlalchemy.url", settings.database_url)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Emit SQL to stdout without a live DB connection (`alembic upgrade
    head --sql`), used for reviewing generated SQL before applying it."""
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
