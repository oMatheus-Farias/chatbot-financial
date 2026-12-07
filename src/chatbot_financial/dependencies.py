from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from chatbot_financial.infrastructure.database import get_db_session
from chatbot_financial.infrastructure.sqlalchemy_message_repository import (
    SqlAlchemyMessageRepository,
)
from chatbot_financial.receive_telegram_message import (
    ReceiveTelegramMessageUseCase,
)


def get_receive_telegram_message_use_case(
    session: Annotated[Session, Depends(get_db_session)],
) -> ReceiveTelegramMessageUseCase:
    message_repository = SqlAlchemyMessageRepository(session)
    return ReceiveTelegramMessageUseCase(message_repository)
