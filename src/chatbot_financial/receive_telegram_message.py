import logging
from datetime import UTC, datetime, timedelta

from chatbot_financial.expense_processing import (
    ClarificationField,
    ExpenseProcessor,
    ProcessingOutcome,
    ProcessingResult,
    ProcessingStatus,
    ReplyStatus,
)
from chatbot_financial.message_repository import ClaimResult, MessageRepository
from chatbot_financial.sensitive_data_masker import mask_sensitive_data
from chatbot_financial.settings import Settings
from chatbot_financial.telegram_message_sender import TelegramMessageSender

logger = logging.getLogger(__name__)


class UpdateAlreadyProcessing(Exception):
    """Telegram delivered an update that another request currently owns."""


class ReceiveTelegramMessageUseCase:
    def __init__(
        self,
        message_repository: MessageRepository,
        expense_processor: ExpenseProcessor,
        telegram_message_sender: TelegramMessageSender,
        settings: Settings,
    ) -> None:
        self._message_repository = message_repository
        self._expense_processor = expense_processor
        self._telegram_message_sender = telegram_message_sender
        self._settings = settings

    def execute(
        self,
        *,
        update_id: int,
        telegram_user_id: int,
        telegram_chat_id: int,
        telegram_message_id: int,
        first_name: str,
        language_code: str | None,
        text: str,
        telegram_sent_at: datetime,
    ) -> None:
        print(f"[TRACE] use_case started update_id={update_id}")
        masked_text = mask_sensitive_data(text)
        print(f"[TRACE] use_case input masked update_id={update_id}")
        stored_update = self._message_repository.save_received_update(
            update_id=update_id,
            telegram_user_id=telegram_user_id,
            telegram_chat_id=telegram_chat_id,
            telegram_message_id=telegram_message_id,
            first_name=first_name,
            language_code=language_code,
            masked_text=masked_text,
            telegram_sent_at=telegram_sent_at,
        )
        print(
            f"[TRACE] use_case update saved update_id={update_id} "
            f"processing_status={stored_update.processing_status.value}"
        )
        if stored_update.processing_status is ProcessingStatus.COMPLETED:
            print(f"[TRACE] use_case duplicate completed update_id={update_id}")
            logger.info("Telegram update %s was already completed", update_id)
            return

        now = datetime.now(UTC)
        stale_before = now - timedelta(
            seconds=self._settings.processing_stale_after_seconds
        )
        claim = self._message_repository.claim_for_processing(
            update_id=update_id,
            now=now,
            stale_before=stale_before,
        )
        print(
            f"[TRACE] use_case claim result update_id={update_id} result={claim.value}"
        )
        if claim is ClaimResult.COMPLETED:
            logger.info("Telegram update %s was already completed", update_id)
            return
        if claim is ClaimResult.BUSY:
            raise UpdateAlreadyProcessing

        try:
            print(f"[TRACE] processor started update_id={update_id}")
            result = self._expense_processor.process(text=stored_update.message_text)
            print(
                f"[TRACE] processor finished update_id={update_id} "
                f"outcome={result.outcome.value} expenses={len(result.expenses)}"
            )
            reply_text = self._build_reply(result)
            self._message_repository.complete_with_expenses(
                update_id=update_id,
                outcome=result.outcome,
                expenses=result.expenses,
                completed_at=datetime.now(UTC),
                reply_status=ReplyStatus.PENDING,
            )
            print(f"[TRACE] result persisted update_id={update_id}")
        except Exception as error:
            print(
                f"[TRACE] use_case processing_failed update_id={update_id} "
                f"error_type={type(error).__name__}"
            )
            try:
                self._message_repository.mark_failed(update_id=update_id)
            except Exception as status_error:
                logger.error(
                    "Could not record failed state for Telegram update %s (%s)",
                    update_id,
                    type(status_error).__name__,
                )
            logger.error(
                "Could not complete Telegram update %s (%s)",
                update_id,
                type(error).__name__,
            )
            raise

        try:
            print(f"[TRACE] telegram send started update_id={update_id}")
            self._telegram_message_sender.send_message(
                chat_id=stored_update.telegram_chat_id,
                text=reply_text,
            )
        except Exception as error:
            reply_status = ReplyStatus.FAILED
            print(
                f"[TRACE] telegram send failed update_id={update_id} "
                f"error_type={type(error).__name__}"
            )
            logger.warning(
                "Telegram reply failed for update %s (%s)",
                update_id,
                type(error).__name__,
            )
        else:
            reply_status = ReplyStatus.SENT
            print(f"[TRACE] telegram send succeeded update_id={update_id}")

        try:
            self._message_repository.record_reply_status(
                update_id=update_id,
                reply_status=reply_status,
            )
            print(
                f"[TRACE] reply status persisted update_id={update_id} "
                f"reply_status={reply_status.value}"
            )
        except Exception as error:
            logger.error(
                "Could not record reply status for update %s (%s)",
                update_id,
                type(error).__name__,
            )

        logger.info("Telegram update %s completed", update_id)

    @staticmethod
    def _build_reply(result: ProcessingResult) -> str:
        if result.outcome is ProcessingOutcome.EXPENSES:
            expense_count = len(result.expenses)
            if expense_count == 1:
                lines = ["✅ Despesa registrada!", ""]
            else:
                lines = [f"✅ {expense_count} despesas registradas!", ""]

            for index, expense in enumerate(result.expenses, start=1):
                whole_reais, cents = divmod(expense.amount_cents, 100)
                formatted_reais = f"{whole_reais:,}".replace(",", ".")
                formatted_amount = f"R$ {formatted_reais},{cents:02d}"
                formatted_date = expense.expense_date.strftime("%d/%m/%Y")
                if expense_count > 1:
                    lines.append(f"{index}. 🧾 {expense.description}")
                    lines.append(f"   💰 {formatted_amount}")
                    lines.append(f"   📅 {formatted_date}")
                else:
                    lines.append(f"🧾 {expense.description}")
                    lines.append(f"💰 {formatted_amount}")
                    lines.append(f"📅 {formatted_date}")

                if index < expense_count:
                    lines.append("")

            return "\n".join(lines)

        if result.outcome is ProcessingOutcome.NO_EXPENSE:
            return "Não identifiquei uma despesa nessa mensagem."
        if result.outcome is ProcessingOutcome.NEEDS_CLARIFICATION:
            field_labels = {
                ClarificationField.AMOUNT: "valor",
                ClarificationField.DESCRIPTION: "descrição do gasto",
                ClarificationField.EXPENSE_DATE: "data do gasto",
                ClarificationField.CURRENCY: (
                    "valor em reais (não faço conversão de moeda)"
                ),
            }
            missing_details = ", ".join(
                field_labels[field] for field in result.clarification_fields
            )
            return (
                "Para registrar, reenvie a frase completa incluindo: "
                f"{missing_details}."
            )
        if result.outcome is ProcessingOutcome.BLOCKED:
            return (
                "Sou um assistente financeiro e posso ajudar com o registro "
                "de despesas."
            )
        return "Não consegui processar sua mensagem agora. Tente novamente mais tarde."
