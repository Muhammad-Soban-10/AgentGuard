"""AG-T065 evidence: multi-agent trace tests."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.core.org_scope import OrganizationContext, OrganizationScope
from app.domain.registry.enums import DataClass
from app.services.memory_security_service import (
    list_messages_for_session,
    list_messages_for_task,
    record_agent_message,
)


def _scope() -> OrganizationScope:
    return OrganizationScope(OrganizationContext(organization_id=uuid.uuid4()))


def test_a_message_event_is_bound_to_sender_receiver_task_and_session(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    sender = uuid.uuid4()
    receiver = uuid.uuid4()
    session_id = uuid.uuid4()

    event = record_agent_message(
        sqlite_session,
        scope,
        sender_agent_id=sender,
        receiver_agent_id=receiver,
        task_id="task-1",
        session_id=session_id,
        data_classes=[DataClass.CONFIDENTIAL.value],
    )

    assert event.sender_agent_id == sender
    assert event.receiver_agent_id == receiver
    assert event.task_id == "task-1"
    assert event.session_id == session_id
    assert event.data_classes == [DataClass.CONFIDENTIAL.value]


def test_list_messages_for_task_returns_every_message_across_a_three_agent_conversation(
    sqlite_session: Session,
) -> None:
    scope = _scope()
    planner, researcher, writer = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    session_id = uuid.uuid4()
    now = datetime.now(UTC)

    record_agent_message(
        sqlite_session,
        scope,
        sender_agent_id=planner,
        receiver_agent_id=researcher,
        task_id="task-multi",
        session_id=session_id,
        sent_at=now,
    )
    record_agent_message(
        sqlite_session,
        scope,
        sender_agent_id=researcher,
        receiver_agent_id=writer,
        task_id="task-multi",
        session_id=session_id,
        sent_at=now + timedelta(seconds=1),
    )
    record_agent_message(
        sqlite_session,
        scope,
        sender_agent_id=writer,
        receiver_agent_id=planner,
        task_id="task-multi",
        session_id=session_id,
        sent_at=now + timedelta(seconds=2),
    )
    # A message under an unrelated task must not leak into this trace.
    record_agent_message(
        sqlite_session,
        scope,
        sender_agent_id=planner,
        receiver_agent_id=researcher,
        task_id="task-unrelated",
        session_id=uuid.uuid4(),
    )

    trace = list_messages_for_task(sqlite_session, scope, "task-multi")

    assert [event.sender_agent_id for event in trace] == [planner, researcher, writer]
    assert [event.receiver_agent_id for event in trace] == [researcher, writer, planner]


def test_list_messages_for_task_is_ordered_chronologically(sqlite_session: Session) -> None:
    scope = _scope()
    now = datetime.now(UTC)

    record_agent_message(
        sqlite_session,
        scope,
        sender_agent_id=uuid.uuid4(),
        receiver_agent_id=uuid.uuid4(),
        task_id="task-order",
        session_id=uuid.uuid4(),
        sent_at=now + timedelta(seconds=5),
    )
    record_agent_message(
        sqlite_session,
        scope,
        sender_agent_id=uuid.uuid4(),
        receiver_agent_id=uuid.uuid4(),
        task_id="task-order",
        session_id=uuid.uuid4(),
        sent_at=now,
    )

    trace = list_messages_for_task(sqlite_session, scope, "task-order")

    assert trace[0].sent_at < trace[1].sent_at


def test_list_messages_for_session_filters_to_that_session_only(sqlite_session: Session) -> None:
    scope = _scope()
    session_a = uuid.uuid4()
    session_b = uuid.uuid4()

    record_agent_message(
        sqlite_session,
        scope,
        sender_agent_id=uuid.uuid4(),
        receiver_agent_id=uuid.uuid4(),
        task_id="task-1",
        session_id=session_a,
    )
    record_agent_message(
        sqlite_session,
        scope,
        sender_agent_id=uuid.uuid4(),
        receiver_agent_id=uuid.uuid4(),
        task_id="task-1",
        session_id=session_b,
    )

    only_a = list_messages_for_session(sqlite_session, scope, session_a)

    assert len(only_a) == 1
    assert only_a[0].session_id == session_a


def test_messages_are_isolated_per_organization(sqlite_session: Session) -> None:
    scope_one = _scope()
    scope_two = _scope()

    record_agent_message(
        sqlite_session,
        scope_one,
        sender_agent_id=uuid.uuid4(),
        receiver_agent_id=uuid.uuid4(),
        task_id="task-shared-id",
        session_id=uuid.uuid4(),
    )

    assert list_messages_for_task(sqlite_session, scope_two, "task-shared-id") == []
