"""Persistent local orders. All amounts are fictional USD cents."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import JSON, DateTime, Integer, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class SupportOrder(Base):
    __tablename__ = "support_demo_orders"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    organization_id: Mapped[UUID] = mapped_column(Uuid, index=True)
    session_id: Mapped[UUID] = mapped_column(Uuid, unique=True)
    approval_id: Mapped[UUID | None] = mapped_column(Uuid, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    amount_cents: Mapped[int] = mapped_column(Integer)
    refunded_cents: Mapped[int] = mapped_column(Integer, default=0)
    destination: Mapped[str] = mapped_column(String(32), default="original payment method")
    decisions: Mapped[list[dict[str, str]]] = mapped_column(JSON, default=list)
