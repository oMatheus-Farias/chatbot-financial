import httpx
import pytest

from chatbot_financial.infrastructure.telegram_bot_client import TelegramBotClient
from chatbot_financial.telegram_message_sender import TelegramMessageSendError


def test_sends_message_and_accepts_telegram_success() -> None:
    captured: dict[str, object] = {}

    def respond(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["json"] = request.read().decode()
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 1}})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        bot = TelegramBotClient(client, "secret-token")
        bot.send_message(chat_id=123, text="Resposta segura")

    assert captured["url"] == ("https://api.telegram.org/botsecret-token/sendMessage")
    assert captured["json"] == '{"chat_id":123,"text":"Resposta segura"}'


def test_hides_token_from_http_error() -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text="unauthorized")

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        bot = TelegramBotClient(client, "secret-token")

        with pytest.raises(TelegramMessageSendError) as error:
            bot.send_message(chat_id=123, text="Mensagem privada")

    assert "secret-token" not in str(error.value)
    assert "Mensagem privada" not in str(error.value)


def test_rejects_telegram_failure_response() -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"ok": False, "description": "bot was blocked"},
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        bot = TelegramBotClient(client, "secret-token")

        with pytest.raises(TelegramMessageSendError):
            bot.send_message(chat_id=123, text="Resposta")
