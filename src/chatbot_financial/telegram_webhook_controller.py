import secrets
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, status

from chatbot_financial.dependencies import (
    get_receive_telegram_message_use_case,
)
from chatbot_financial.receive_telegram_message import (
    ReceiveTelegramMessageUseCase,
)
from chatbot_financial.settings import Settings, get_settings
from chatbot_financial.telegram_schemas import TelegramUpdate

router = APIRouter(prefix="/telegram", tags=["Telegram"])


@router.post("/webhook", status_code=status.HTTP_200_OK)
def receive_telegram_webhook(
    update: TelegramUpdate,
    use_case: Annotated[
        ReceiveTelegramMessageUseCase,
        Depends(get_receive_telegram_message_use_case),
    ],
    settings: Annotated[Settings, Depends(get_settings)],
    secret_token: Annotated[
        str | None,
        Header(alias="X-Telegram-Bot-Api-Secret-Token"),
    ] = None,
) -> dict[str, bool]:
    expected_secret = settings.telegram_webhook_secret.get_secret_value()

    if secret_token is None or not secrets.compare_digest(
        secret_token.encode("utf-8"),
        expected_secret.encode("utf-8"),
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid webhook secret",
        )

    message = update.message
    if (
        message is None
        or message.chat.type != "private"
        or message.sender is None
        or message.text is None
    ):
        return {"ok": True}

    telegram_sent_at = datetime.fromtimestamp(message.date, tz=UTC)

    use_case.execute(
        update_id=update.update_id,
        telegram_user_id=message.sender.id,
        telegram_chat_id=message.chat.id,
        telegram_message_id=message.message_id,
        first_name=message.sender.first_name,
        language_code=message.sender.language_code,
        text=message.text,
        telegram_sent_at=telegram_sent_at,
    )

    return {"ok": True}
