import httpx
from pydantic import BaseModel, ValidationError

from chatbot_financial.telegram_message_sender import TelegramMessageSendError


class TelegramApiResponse(BaseModel):
    ok: bool
    description: str | None = None


class TelegramBotClient:
    def __init__(self, http_client: httpx.Client, bot_token: str) -> None:
        self._http_client = http_client
        self._bot_token = bot_token

    def send_message(self, *, chat_id: int, text: str) -> None:
        url = f"https://api.telegram.org/bot{self._bot_token}/sendMessage"
        print("[TRACE] telegram client sending sendMessage request")
        try:
            response = self._http_client.post(
                url,
                json={"chat_id": chat_id, "text": text},
            )
            response.raise_for_status()
            telegram_response = TelegramApiResponse.model_validate(response.json())
        except (httpx.HTTPError, ValueError, ValidationError) as error:
            print(
                "[TRACE] telegram client request failed "
                f"error_type={type(error).__name__}"
            )
            raise TelegramMessageSendError from None

        if not telegram_response.ok:
            print("[TRACE] telegram client response indicated failure")
            raise TelegramMessageSendError
        print("[TRACE] telegram client response ok=true")
