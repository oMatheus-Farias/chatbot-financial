from pydantic import BaseModel, Field


class TelegramUser(BaseModel):
    id: int
    first_name: str
    language_code: str | None = None


class TelegramChat(BaseModel):
    id: int
    type: str


class TelegramMessage(BaseModel):
    message_id: int
    date: int
    chat: TelegramChat
    sender: TelegramUser | None = Field(
        default=None,
        validation_alias="from",
    )
    text: str | None = None


class TelegramUpdate(BaseModel):
    update_id: int
    message: TelegramMessage | None = None
