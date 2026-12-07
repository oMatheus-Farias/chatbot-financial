import logging
from datetime import datetime

from chatbot_financial.message_repository import MessageRepository

logger = logging.getLogger(__name__)


class ReceiveTelegramMessageUseCase:
    def __init__(self, message_repository: MessageRepository) -> None:
        self._message_repository = message_repository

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
        was_saved = self._message_repository.save(
            update_id=update_id,
            telegram_user_id=telegram_user_id,
            telegram_chat_id=telegram_chat_id,
            telegram_message_id=telegram_message_id,
            first_name=first_name,
            language_code=language_code,
            text=text,
            telegram_sent_at=telegram_sent_at,
        )

        if was_saved:
            logger.info("Telegram update %s persisted", update_id)
        else:
            logger.info("Telegram update %s was already persisted", update_id)
