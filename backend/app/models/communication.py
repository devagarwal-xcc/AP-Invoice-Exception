"""Email threads with suppliers and requesters."""

from sqlalchemy import Boolean, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, EpochMillis


class ThreadRow(Base):
    __tablename__ = "email_threads"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    position: Mapped[int] = mapped_column(Integer, index=True)  # creation order
    invoice_id: Mapped[str] = mapped_column(ForeignKey("invoices.id", ondelete="CASCADE"), index=True)
    counterpart_name: Mapped[str] = mapped_column(String(200))
    counterpart_email: Mapped[str] = mapped_column(String(320))
    counterpart_type: Mapped[str] = mapped_column(String(10))  # supplier | requester
    subject: Mapped[str] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(20))  # Awaiting reply | Replied | Follow-up sent | Closed
    unread: Mapped[bool] = mapped_column(Boolean, default=False)
    last_outbound_at: Mapped[float] = mapped_column(EpochMillis)

    messages: Mapped[list["MessageRow"]] = relationship(
        back_populates="thread",
        cascade="all, delete-orphan",
        order_by="MessageRow.position",
    )


class MessageRow(Base):
    __tablename__ = "email_messages"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    thread_id: Mapped[str] = mapped_column(ForeignKey("email_threads.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    direction: Mapped[str] = mapped_column(String(3))  # out | in
    from_name: Mapped[str] = mapped_column(String(200))
    from_email: Mapped[str] = mapped_column(String(320))
    to_name: Mapped[str] = mapped_column(String(200))
    to_email: Mapped[str] = mapped_column(String(320))
    cc: Mapped[str | None] = mapped_column(String(1000))
    ts: Mapped[float] = mapped_column(EpochMillis)
    subject: Mapped[str] = mapped_column(String(500))
    body: Mapped[str] = mapped_column(Text)
    drafted_by_agent: Mapped[bool | None] = mapped_column(Boolean)
    approved_by: Mapped[str | None] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(10))  # query | followup | reply | notice

    thread: Mapped[ThreadRow] = relationship(back_populates="messages")
