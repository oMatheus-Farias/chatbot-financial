from datetime import datetime

from sqlalchemy import and_, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from chatbot_financial.expense_processing import (
    ExpenseDraft,
    ProcessingOutcome,
    ProcessingStatus,
    ReplyStatus,
)
from chatbot_financial.infrastructure.models import Expense, TelegramUpdate, User
from chatbot_financial.message_repository import (
    ClaimResult,
    StoredTelegramUpdate,
)


class SqlAlchemyMessageRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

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
    ) -> StoredTelegramUpdate:
        with self._session.begin():
            create_user = (
                insert(User)
                .values(
                    telegram_user_id=telegram_user_id,
                    telegram_chat_id=telegram_chat_id,
                    first_name=first_name,
                    language_code=language_code,
                )
                .on_conflict_do_nothing(index_elements=[User.telegram_user_id])
                .returning(User.id)
            )
            user_id = self._session.scalar(create_user)
            user_was_created = user_id is not None
            if user_id is None:
                user_id = self._session.scalar(
                    select(User.id).where(User.telegram_user_id == telegram_user_id)
                )
            if user_id is None:
                raise RuntimeError("Could not create or find the Telegram user")
            print(
                f"[TRACE] repository user {'created' if user_was_created else 'reused'}"
            )

            create_update = (
                insert(TelegramUpdate)
                .values(
                    telegram_update_id=update_id,
                    user_id=user_id,
                    telegram_chat_id=telegram_chat_id,
                    telegram_message_id=telegram_message_id,
                    message_text=masked_text,
                    telegram_sent_at=telegram_sent_at,
                    processing_status=ProcessingStatus.PENDING.value,
                    reply_status=ReplyStatus.NOT_REQUIRED.value,
                )
                .on_conflict_do_nothing(
                    index_elements=[TelegramUpdate.telegram_update_id]
                )
                .returning(TelegramUpdate.id)
            )
            database_id = self._session.scalar(create_update)
            record = (
                self._session.get(TelegramUpdate, database_id)
                if database_id is not None
                else self._session.scalar(
                    select(TelegramUpdate).where(
                        TelegramUpdate.telegram_update_id == update_id
                    )
                )
            )
            if record is None:
                raise RuntimeError("Could not create or find the Telegram update")
            update_was_created = database_id is not None
            stored_update = StoredTelegramUpdate(
                database_id=record.id,
                telegram_update_id=record.telegram_update_id,
                telegram_chat_id=record.telegram_chat_id,
                user_id=record.user_id,
                message_text=record.message_text,
                processing_status=ProcessingStatus(record.processing_status),
                processing_started_at=record.processing_started_at,
            )
        print(
            f"[TRACE] repository transaction committed update_id={update_id} "
            f"user={'created' if user_was_created else 'reused'} "
            f"update={'inserted' if update_was_created else 'already_exists'}"
        )
        return stored_update

    def claim_for_processing(
        self,
        *,
        update_id: int,
        now: datetime,
        stale_before: datetime,
    ) -> ClaimResult:
        claim_update = (
            update(TelegramUpdate)
            .where(TelegramUpdate.telegram_update_id == update_id)
            .where(
                or_(
                    TelegramUpdate.processing_status.in_(
                        [ProcessingStatus.PENDING.value, ProcessingStatus.FAILED.value]
                    ),
                    and_(
                        TelegramUpdate.processing_status
                        == ProcessingStatus.PROCESSING.value,
                        TelegramUpdate.processing_started_at.is_not(None),
                        TelegramUpdate.processing_started_at < stale_before,
                    ),
                )
            )
            .values(
                processing_status=ProcessingStatus.PROCESSING.value,
                processing_started_at=now,
                processing_completed_at=None,
                processing_outcome=None,
                reply_status=ReplyStatus.NOT_REQUIRED.value,
            )
            .returning(TelegramUpdate.id)
        )

        with self._session.begin():
            if self._session.scalar(claim_update) is not None:
                print(f"[TRACE] repository claim acquired update_id={update_id}")
                return ClaimResult.CLAIMED

            current_status = self._session.scalar(
                select(TelegramUpdate.processing_status).where(
                    TelegramUpdate.telegram_update_id == update_id
                )
            )
            if current_status == ProcessingStatus.COMPLETED.value:
                print(f"[TRACE] repository claim completed update_id={update_id}")
                return ClaimResult.COMPLETED
            if current_status == ProcessingStatus.PROCESSING.value:
                print(f"[TRACE] repository claim busy update_id={update_id}")
                return ClaimResult.BUSY
            if current_status is None:
                raise RuntimeError("Telegram update does not exist")
            raise RuntimeError("Telegram update could not be claimed")

    def complete_with_expenses(
        self,
        *,
        update_id: int,
        outcome: ProcessingOutcome,
        expenses: list[ExpenseDraft],
        completed_at: datetime,
        reply_status: ReplyStatus,
    ) -> None:
        with self._session.begin():
            record = self._session.scalar(
                select(TelegramUpdate).where(
                    TelegramUpdate.telegram_update_id == update_id
                )
            )
            if record is None:
                raise RuntimeError("Telegram update does not exist")
            if record.processing_status != ProcessingStatus.PROCESSING.value:
                raise RuntimeError("Telegram update is not being processed")
            if outcome is ProcessingOutcome.EXPENSES and not expenses:
                raise ValueError("The expenses outcome requires expenses")
            if outcome is not ProcessingOutcome.EXPENSES and expenses:
                raise ValueError("This outcome cannot contain expenses")

            self._session.add_all(
                [
                    Expense(
                        user_id=record.user_id,
                        source_update_id=record.id,
                        source_expense_index=index,
                        amount_cents=draft.amount_cents,
                        currency_code=draft.currency_code,
                        description=draft.description,
                        category=draft.category,
                        expense_date=draft.expense_date,
                    )
                    for index, draft in enumerate(expenses)
                ]
            )
            record.processing_status = ProcessingStatus.COMPLETED.value
            record.processing_outcome = outcome.value
            record.processing_completed_at = completed_at
            record.reply_status = reply_status.value
        print(
            f"[TRACE] repository completion committed update_id={update_id} "
            f"outcome={outcome.value} expenses={len(expenses)}"
        )

    def mark_failed(self, *, update_id: int) -> None:
        print(f"[TRACE] repository marking failed update_id={update_id}")
        with self._session.begin():
            self._session.execute(
                update(TelegramUpdate)
                .where(TelegramUpdate.telegram_update_id == update_id)
                .where(
                    TelegramUpdate.processing_status
                    == ProcessingStatus.PROCESSING.value
                )
                .values(processing_status=ProcessingStatus.FAILED.value)
            )

    def record_reply_status(
        self,
        *,
        update_id: int,
        reply_status: ReplyStatus,
    ) -> None:
        print(
            f"[TRACE] repository saving reply status update_id={update_id} "
            f"reply_status={reply_status.value}"
        )
        with self._session.begin():
            self._session.execute(
                update(TelegramUpdate)
                .where(TelegramUpdate.telegram_update_id == update_id)
                .where(
                    TelegramUpdate.processing_status
                    == ProcessingStatus.COMPLETED.value
                )
                .values(reply_status=reply_status.value)
            )
