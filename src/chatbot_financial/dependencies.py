from typing import Annotated, cast

import httpx
from fastapi import Depends, Request
from sqlalchemy.orm import Session

from chatbot_financial.expense_processing_graph import LangGraphExpenseProcessor
from chatbot_financial.infrastructure.database import get_db_session
from chatbot_financial.infrastructure.sqlalchemy_message_repository import (
    SqlAlchemyMessageRepository,
)
from chatbot_financial.infrastructure.telegram_bot_client import TelegramBotClient
from chatbot_financial.receive_telegram_message import ReceiveTelegramMessageUseCase
from chatbot_financial.settings import Settings, get_settings


def get_receive_telegram_message_use_case(
    request: Request,
    session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> ReceiveTelegramMessageUseCase:
    http_client = cast(httpx.Client, request.app.state.http_client)
    return ReceiveTelegramMessageUseCase(
        message_repository=SqlAlchemyMessageRepository(session),
        expense_processor=LangGraphExpenseProcessor(),
        telegram_message_sender=TelegramBotClient(
            http_client=http_client,
            bot_token=settings.telegram_bot_token.get_secret_value(),
        ),
        settings=settings,
    )
