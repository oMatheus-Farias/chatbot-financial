from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol

from chatbot_financial.expense_processing import (
    ExpenseDraft,
    ProcessingOutcome,
    ProcessingStatus,
    ReplyStatus,
)


class ClaimResult(StrEnum):
    CLAIMED = "claimed"
    COMPLETED = "completed"
    BUSY = "busy"


@dataclass(frozen=True)
class StoredTelegramUpdate:
    database_id: int
    telegram_update_id: int
    telegram_chat_id: int
    user_id: int
    message_text: str
    processing_status: ProcessingStatus
    processing_started_at: datetime | None


class MessageRepository(Protocol):
    def save_received_update(
        self,
        *,
        update_id: int,
        telegram_user_id: int,
        telegram_chat_id: int,
        telegram_message_id: int,
        first_name: str,
        language_code: str | None,
        masked_text: str,
        telegram_sent_at: datetime,
    ) -> StoredTelegramUpdate: ...

    def claim_for_processing(
        self,
        *,
        update_id: int,
        now: datetime,
        stale_before: datetime,
    ) -> ClaimResult: ...

    def complete_with_expenses(
        self,
        *,
        update_id: int,
        outcome: ProcessingOutcome,
        expenses: list[ExpenseDraft],
        completed_at: datetime,
        reply_status: ReplyStatus,
    ) -> None: ...

    def mark_failed(self, *, update_id: int) -> None: ...

    def record_reply_status(
        self,
        *,
        update_id: int,
        reply_status: ReplyStatus,
    ) -> None: ...
