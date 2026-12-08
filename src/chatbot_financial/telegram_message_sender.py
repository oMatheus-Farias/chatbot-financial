from typing import Protocol


class TelegramMessageSendError(Exception):
    """Telegram did not confirm the message delivery."""


class TelegramMessageSender(Protocol):
    def send_message(self, *, chat_id: int, text: str) -> None: ...
