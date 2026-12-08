import logging
import secrets
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, status

from chatbot_financial.dependencies import (
    get_receive_telegram_message_use_case,
)
from chatbot_financial.receive_telegram_message import (
    ReceiveTelegramMessageUseCase,
    UpdateAlreadyProcessing,
)
from chatbot_financial.settings import Settings, get_settings
from chatbot_financial.telegram_schemas import TelegramUpdate

router = APIRouter(prefix="/telegram", tags=["Telegram"])
logger = logging.getLogger(__name__)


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
    print(f"[TRACE] webhook received update_id={update.update_id}")
    expected_secret = settings.telegram_webhook_secret.get_secret_value()

    if secret_token is None or not secrets.compare_digest(
        secret_token.encode("utf-8"),
        expected_secret.encode("utf-8"),
    ):
        print(
            f"[TRACE] webhook rejected update_id={update.update_id} "
            "reason=invalid_secret"
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid webhook secret",
        )

    message = update.message
    if message is None:
        print(
            f"[TRACE] webhook ignored update_id={update.update_id} "
            "reason=message_missing"
        )
        return {"ok": True}
    if message.chat.type != "private":
        print(
            f"[TRACE] webhook ignored update_id={update.update_id} "
            f"reason=unsupported_chat_type chat_type={message.chat.type}"
        )
        return {"ok": True}
    if message.sender is None:
        print(
            f"[TRACE] webhook ignored update_id={update.update_id} "
            "reason=sender_missing"
        )
        return {"ok": True}
    if message.text is None:
        print(
            f"[TRACE] webhook ignored update_id={update.update_id} "
            "reason=text_missing"
        )
        return {"ok": True}

    telegram_sent_at = datetime.fromtimestamp(message.date, tz=UTC)

    try:
        print(f"[TRACE] webhook dispatching update_id={update.update_id}")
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
        print(f"[TRACE] webhook completed update_id={update.update_id}")
    except UpdateAlreadyProcessing:
        print(f"[TRACE] webhook busy update_id={update.update_id}")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Update is already processing",
        ) from None
    except Exception as error:
        print(
            f"[TRACE] webhook failed update_id={update.update_id} "
            f"error_type={type(error).__name__}"
        )
        logger.error(
            "Telegram update %s failed (%s)",
            update.update_id,
            type(error).__name__,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Internal processing error",
        ) from None

    return {"ok": True}
