from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from chatbot_financial.infrastructure.database import Base


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint(
            "telegram_user_id",
            name="uq_users_telegram_user_id",
        ),
        UniqueConstraint(
            "telegram_chat_id",
            name="uq_users_telegram_chat_id",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    telegram_user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    telegram_chat_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    first_name: Mapped[str] = mapped_column(String(255), nullable=False)
    language_code: Mapped[str | None] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


class TelegramUpdate(Base):
    __tablename__ = "telegram_updates"
    __table_args__ = (
        UniqueConstraint(
            "telegram_update_id",
            name="uq_telegram_updates_telegram_update_id",
        ),
        CheckConstraint(
            "processing_status IN ('pending', 'processing', 'completed', 'failed')",
            name="ck_telegram_updates_processing_status",
        ),
        CheckConstraint(
            "processing_outcome IS NULL OR processing_outcome IN "
            "('expenses', 'no_expense', 'needs_clarification', 'blocked', 'internal_error')",
            name="ck_telegram_updates_processing_outcome",
        ),
        CheckConstraint(
            "reply_status IN ('not_required', 'pending', 'sent', 'failed')",
            name="ck_telegram_updates_reply_status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    telegram_update_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    telegram_chat_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    telegram_message_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    message_text: Mapped[str] = mapped_column(Text, nullable=False)
    processing_status: Mapped[str] = mapped_column(
        String(24), server_default=text("'pending'"), nullable=False
    )
    processing_outcome: Mapped[str | None] = mapped_column(String(32))
    processing_started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    processing_completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    reply_status: Mapped[str] = mapped_column(
        String(24), server_default=text("'not_required'"), nullable=False
    )
    telegram_sent_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


class Expense(Base):
    __tablename__ = "expenses"
    __table_args__ = (
        CheckConstraint(
            "amount_cents > 0",
            name="ck_expenses_amount_cents_positive",
        ),
        UniqueConstraint(
            "source_update_id",
            "source_expense_index",
            name="uq_expenses_source_update_index",
        ),
        Index(
            "ix_expenses_user_id_expense_date",
            "user_id",
            "expense_date",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    source_update_id: Mapped[int] = mapped_column(
        ForeignKey("telegram_updates.id", ondelete="RESTRICT"),
        nullable=False,
    )
    source_expense_index: Mapped[int] = mapped_column(Integer, nullable=False)
    amount_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency_code: Mapped[str] = mapped_column(
        String(3),
        server_default=text("'BRL'"),
        nullable=False,
    )
    description: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str | None] = mapped_column(String(100))
    expense_date: Mapped[date] = mapped_column(Date, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
