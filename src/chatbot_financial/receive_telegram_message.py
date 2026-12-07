from chatbot_financial.message_repository import MessageRepository


class ReceiveTelegramMessageUseCase:
    def __init__(self, message_repository: MessageRepository) -> None:
        self._message_repository = message_repository

    def execute(self, *, chat_id: int, text: str) -> None:
        print(f"[Telegram] Mensagem recebida do chat {chat_id}: {text!r}")
        self._message_repository.save(chat_id=chat_id, text=text)
