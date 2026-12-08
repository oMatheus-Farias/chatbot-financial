"""Add synchronous Telegram update processing state.

Revision ID: 20261207proc
Revises: d433440a2e56
Create Date: 2026-12-07
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "20261207proc"
down_revision: str | None = "d433440a2e56"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "telegram_updates",
        sa.Column(
            "processing_status",
            sa.String(length=24),
            server_default=sa.text("'completed'"),
            nullable=False,
        ),
    )
    op.add_column(
        "telegram_updates",
        sa.Column("processing_outcome", sa.String(length=32), nullable=True),
    )
    op.add_column(
        "telegram_updates",
        sa.Column("processing_started_at", sa.DateTime(timezone=True)),
    )
    op.add_column(
        "telegram_updates",
        sa.Column("processing_completed_at", sa.DateTime(timezone=True)),
    )
    op.add_column(
        "telegram_updates",
        sa.Column(
            "reply_status",
            sa.String(length=24),
            server_default=sa.text("'not_required'"),
            nullable=False,
        ),
    )
    op.add_column(
        "expenses",
        sa.Column("source_expense_index", sa.Integer(), nullable=True),
    )
    op.execute(
        sa.text(
            """
            WITH ranked_expenses AS (
                SELECT id,
                       ROW_NUMBER() OVER (
                           PARTITION BY source_update_id ORDER BY id
                       ) - 1 AS expense_index
                FROM expenses
            )
            UPDATE expenses AS expense
            SET source_expense_index = ranked_expenses.expense_index
            FROM ranked_expenses
            WHERE expense.id = ranked_expenses.id
            """
        )
    )
    op.alter_column("expenses", "source_expense_index", nullable=False)

    op.create_check_constraint(
        "ck_telegram_updates_processing_status",
        "telegram_updates",
        "processing_status IN ('pending', 'processing', 'completed', 'failed')",
    )
    op.create_check_constraint(
        "ck_telegram_updates_processing_outcome",
        "telegram_updates",
        "processing_outcome IS NULL OR processing_outcome IN "
        "('expenses', 'no_expense', 'needs_clarification', 'blocked', 'internal_error')",
    )
    op.create_check_constraint(
        "ck_telegram_updates_reply_status",
        "telegram_updates",
        "reply_status IN ('not_required', 'pending', 'sent', 'failed')",
    )
    op.create_unique_constraint(
        "uq_expenses_source_update_index",
        "expenses",
        ["source_update_id", "source_expense_index"],
    )
    op.alter_column(
        "telegram_updates",
        "processing_status",
        server_default=sa.text("'pending'"),
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_expenses_source_update_index", "expenses", type_="unique"
    )
    op.drop_constraint(
        "ck_telegram_updates_reply_status", "telegram_updates", type_="check"
    )
    op.drop_constraint(
        "ck_telegram_updates_processing_outcome", "telegram_updates", type_="check"
    )
    op.drop_constraint(
        "ck_telegram_updates_processing_status", "telegram_updates", type_="check"
    )
    op.drop_column("expenses", "source_expense_index")
    op.drop_column("telegram_updates", "reply_status")
    op.drop_column("telegram_updates", "processing_completed_at")
    op.drop_column("telegram_updates", "processing_started_at")
    op.drop_column("telegram_updates", "processing_outcome")
    op.drop_column("telegram_updates", "processing_status")
