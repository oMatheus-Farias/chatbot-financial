from datetime import UTC, date, datetime

import pytest
from pydantic import SecretStr

from chatbot_financial.expense_processing import (
    ExpenseDraft,
    ProcessingOutcome,
    ProcessingResult,
    ProcessingStatus,
    ReplyStatus,
)
from chatbot_financial.message_repository import (
    ClaimResult,
    StoredTelegramUpdate,
)
from chatbot_financial.receive_telegram_message import (
    ReceiveTelegramMessageUseCase,
    UpdateAlreadyProcessing,
)
from chatbot_financial.settings import Settings
from chatbot_financial.telegram_message_sender import TelegramMessageSendError


class FakeRepository:
    def __init__(self, status: ProcessingStatus = ProcessingStatus.PENDING) -> None:
        self.status = status
        self.claim_result = ClaimResult.CLAIMED
        self.saved_text = ""
        self.completion: (
            tuple[ProcessingOutcome, list[ExpenseDraft], ReplyStatus] | None
        ) = None
        self.reply_status: ReplyStatus | None = None
        self.failed = False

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
        self.saved_text = masked_text
        return StoredTelegramUpdate(
            database_id=10,
            telegram_update_id=update_id,
            telegram_chat_id=telegram_chat_id,
            user_id=20,
            message_text=self.saved_text,
            processing_status=self.status,
            processing_started_at=None,
        )

    def claim_for_processing(
        self, *, update_id: int, now: datetime, stale_before: datetime
    ) -> ClaimResult:
        return self.claim_result

    def complete_with_expenses(
        self,
        *,
        update_id: int,
        outcome: ProcessingOutcome,
        expenses: list[ExpenseDraft],
        completed_at: datetime,
        reply_status: ReplyStatus,
    ) -> None:
        self.completion = (outcome, expenses, reply_status)

    def mark_failed(self, *, update_id: int) -> None:
        self.failed = True

    def record_reply_status(self, *, update_id: int, reply_status: ReplyStatus) -> None:
        self.reply_status = reply_status


class FakeProcessor:
    def __init__(self, result: ProcessingResult) -> None:
        self.result = result
        self.received_text: str | None = None

    def process(self, *, text: str) -> ProcessingResult:
        self.received_text = text
        return self.result


class FakeSender:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.sent: tuple[int, str] | None = None

    def send_message(self, *, chat_id: int, text: str) -> None:
        if self.fail:
            raise TelegramMessageSendError
        self.sent = (chat_id, text)


def make_settings() -> Settings:
    return Settings(
        database_url="postgresql+psycopg://test:test@localhost/test",
        telegram_bot_token=SecretStr("test-token"),
        telegram_webhook_secret=SecretStr("test-secret"),
        processing_stale_after_seconds=300,
        groq_api_key=SecretStr("test-groq-key"),
    )


def execute(use_case: ReceiveTelegramMessageUseCase, text: str) -> None:
    use_case.execute(
        update_id=123,
        telegram_user_id=456,
        telegram_chat_id=456,
        telegram_message_id=789,
        first_name="Test",
        language_code="pt-br",
        text=text,
        telegram_sent_at=datetime(2026, 12, 7, tzinfo=UTC),
    )


def test_masks_text_before_persisting_and_processing() -> None:
    repository = FakeRepository()
    processor = FakeProcessor(ProcessingResult(outcome=ProcessingOutcome.NO_EXPENSE))
    sender = FakeSender()
    use_case = ReceiveTelegramMessageUseCase(
        repository, processor, sender, make_settings()
    )

    execute(use_case, "senha: segredo 123.456.789-00")

    assert "segredo" not in repository.saved_text
    assert "123.456.789-00" not in repository.saved_text
    assert processor.received_text == repository.saved_text
    assert repository.completion == (
        ProcessingOutcome.NO_EXPENSE,
        [],
        ReplyStatus.PENDING,
    )
    assert sender.sent == (456, "Não identifiquei uma despesa nessa mensagem.")
    assert repository.reply_status is ReplyStatus.SENT


def test_completed_duplicate_does_not_process_or_reply() -> None:
    repository = FakeRepository(ProcessingStatus.COMPLETED)
    processor = FakeProcessor(ProcessingResult(outcome=ProcessingOutcome.NO_EXPENSE))
    sender = FakeSender()
    use_case = ReceiveTelegramMessageUseCase(
        repository, processor, sender, make_settings()
    )

    execute(use_case, "mensagem repetida")

    assert processor.received_text is None
    assert sender.sent is None
    assert repository.completion is None


def test_busy_duplicate_raises_for_webhook_retry() -> None:
    repository = FakeRepository()
    repository.claim_result = ClaimResult.BUSY
    use_case = ReceiveTelegramMessageUseCase(
        repository,
        FakeProcessor(ProcessingResult(outcome=ProcessingOutcome.NO_EXPENSE)),
        FakeSender(),
        make_settings(),
    )

    with pytest.raises(UpdateAlreadyProcessing):
        execute(use_case, "duplicada")


def test_expenses_are_persisted_and_reply_failure_does_not_raise() -> None:
    repository = FakeRepository()
    expense = ExpenseDraft(
        amount_cents=1250,
        description="café",
        expense_date=date(2026, 12, 7),
    )
    processor = FakeProcessor(
        ProcessingResult(outcome=ProcessingOutcome.EXPENSES, expenses=[expense])
    )
    sender = FakeSender(fail=True)
    use_case = ReceiveTelegramMessageUseCase(
        repository, processor, sender, make_settings()
    )

    execute(use_case, "gastei 12,50 no café")

    assert repository.completion == (
        ProcessingOutcome.EXPENSES,
        [expense],
        ReplyStatus.PENDING,
    )
    assert repository.reply_status is ReplyStatus.FAILED


def test_processor_failure_marks_update_failed_and_propagates() -> None:
    class FailingProcessor:
        def process(self, *, text: str) -> ProcessingResult:
            raise RuntimeError("sensitive internal detail")

    repository = FakeRepository()
    use_case = ReceiveTelegramMessageUseCase(
        repository, FailingProcessor(), FakeSender(), make_settings()
    )

    with pytest.raises(RuntimeError, match="sensitive internal detail"):
        execute(use_case, "mensagem")

    assert repository.failed
