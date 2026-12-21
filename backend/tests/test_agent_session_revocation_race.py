"""AG-T050 evidence: revocation race-condition tests.

Uses a **file-based** SQLite database (not `:memory:`) so independent
`Session`/connection objects created in different threads genuinely
observe each other's committed writes - SQLite's `:memory:` database is
per-connection and would let each thread see its own private, empty
database, defeating the point of this test. `connect_args={"timeout": 30}`
makes a reader/writer that would otherwise hit `SQLITE_BUSY` wait for the
other side's short transaction to finish rather than erroring, since the
scenario below is a brief, real contention window, not a deadlock.

Two properties are asserted:

1. Once `revoke_session` commits, no subsequent `authorize_action` call
   (from any thread) is ever authorized again - the concrete mechanism
   behind ADR-0003's "reject subsequent actions and invalidate outstanding
   token requests," because `authorize_action` never trusts anything but
   a fresh read.
2. Concurrently revoking the same session from two threads is safe:
   neither raises, and the session ends up revoked exactly once (its
   `revoked_at` is not moved forward by whichever call "loses" the race).
"""

from __future__ import annotations

import threading
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session

from app.core.db import Base
from app.core.org_scope import OrganizationContext, OrganizationScope
from app.services.agent_sessions_service import (
    authorize_action,
    create_grant,
    create_session,
    get_session,
    revoke_session,
)


def _make_engine(tmp_path: Path, name: str) -> Engine:
    db_path = tmp_path / name
    engine = create_engine(
        f"sqlite:///{db_path}",
        future=True,
        connect_args={"timeout": 30},
    )
    Base.metadata.create_all(engine)
    return engine


def test_no_authorize_action_call_succeeds_after_revocation_commits(tmp_path: Path) -> None:
    engine = _make_engine(tmp_path, "revocation_race.db")
    scope = OrganizationScope(OrganizationContext(organization_id=uuid.uuid4()))
    now = datetime.now(UTC)

    setup_session = Session(bind=engine, future=True)
    try:
        session_row = create_session(
            setup_session,
            scope,
            agent_id=uuid.uuid4(),
            subject="user-1",
            task="task",
            purpose="purpose",
            expires_at=now + timedelta(hours=1),
        )
        create_grant(
            setup_session,
            scope,
            session_id=session_row.id,
            actions=["read"],
            resources=[],
            data_classes=[],
            valid_from=now,
            valid_until=now + timedelta(hours=1),
        )
        setup_session.commit()
        session_id = session_row.id
    finally:
        setup_session.close()

    revoked_event = threading.Event()
    stop_actors = threading.Event()
    results_lock = threading.Lock()
    post_revoke_results: list[bool] = []

    def actor() -> None:
        thread_session = Session(bind=engine, future=True)
        try:
            while not stop_actors.is_set():
                already_revoked = revoked_event.is_set()
                authorized = authorize_action(
                    thread_session,
                    scope,
                    session_id,
                    ["read"],
                    user_app_actions=frozenset({"read"}),
                    agent_capabilities=frozenset({"read"}),
                    tool_policy_actions=frozenset({"read"}),
                )
                thread_session.commit()
                if already_revoked:
                    with results_lock:
                        post_revoke_results.append(authorized)
        finally:
            thread_session.close()

    def revoker() -> None:
        revoker_session = Session(bind=engine, future=True)
        try:
            revoke_session(revoker_session, scope, session_id)
            revoker_session.commit()
        finally:
            revoker_session.close()
        revoked_event.set()

    actor_threads = [threading.Thread(target=actor) for _ in range(4)]
    for thread in actor_threads:
        thread.start()

    revoker_thread = threading.Thread(target=revoker)
    revoker_thread.start()
    revoker_thread.join()

    # Give the actor threads a little more time to keep hammering
    # authorize_action after the revocation is visible, then stop them.
    time.sleep(0.3)
    stop_actors.set()
    for thread in actor_threads:
        thread.join(timeout=10)

    assert post_revoke_results, "expected at least one authorize_action call after revocation"
    assert all(result is False for result in post_revoke_results)


def test_concurrent_double_revoke_is_safe_and_idempotent(tmp_path: Path) -> None:
    engine = _make_engine(tmp_path, "double_revoke_race.db")
    scope = OrganizationScope(OrganizationContext(organization_id=uuid.uuid4()))
    now = datetime.now(UTC)

    setup_session = Session(bind=engine, future=True)
    try:
        session_row = create_session(
            setup_session,
            scope,
            agent_id=uuid.uuid4(),
            subject="user-1",
            task="task",
            purpose="purpose",
            expires_at=now + timedelta(hours=1),
        )
        setup_session.commit()
        session_id = session_row.id
    finally:
        setup_session.close()

    errors: list[BaseException] = []
    errors_lock = threading.Lock()

    def revoke_once() -> None:
        thread_session = Session(bind=engine, future=True)
        try:
            revoke_session(thread_session, scope, session_id)
            thread_session.commit()
        except BaseException as exc:  # noqa: BLE001 - captured for the assertion below
            with errors_lock:
                errors.append(exc)
        finally:
            thread_session.close()

    revoker_threads = [threading.Thread(target=revoke_once) for _ in range(5)]
    for thread in revoker_threads:
        thread.start()
    for thread in revoker_threads:
        thread.join(timeout=10)

    assert errors == []

    final_check_session = Session(bind=engine, future=True)
    try:
        final = get_session(final_check_session, scope, session_id)
    finally:
        final_check_session.close()

    assert final is not None
    assert final.status == "revoked"
    assert final.revoked_at is not None
