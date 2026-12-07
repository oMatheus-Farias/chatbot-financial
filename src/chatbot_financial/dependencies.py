from chatbot_financial.print_message_repository import PrintMessageRepository
from chatbot_financial.receive_telegram_message import (
    ReceiveTelegramMessageUseCase,
)


def get_receive_telegram_message_use_case() -> ReceiveTelegramMessageUseCase:
    message_repository = PrintMessageRepository()
    return ReceiveTelegramMessageUseCase(message_repository)
