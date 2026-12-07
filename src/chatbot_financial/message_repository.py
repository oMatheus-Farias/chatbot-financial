from datetime import datetime
from typing import Protocol


class MessageRepository(Protocol):
    def save(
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
    ) -> bool: ...
