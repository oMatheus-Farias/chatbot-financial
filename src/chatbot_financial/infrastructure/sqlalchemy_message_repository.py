from datetime import datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from chatbot_financial.infrastructure.models import TelegramUpdate, User


class SqlAlchemyMessageRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def save(
        self,
        *,
        update_id: int,
        telegram_user_id: int,
        telegram_chat_id: int,
        telegram_message_id: int,
        first_name: str,
        language_code: str | None,
        text: str,
        telegram_sent_at: datetime,
    ) -> bool:
        with self._session.begin():
            existing_update_id = self._session.scalar(
                select(TelegramUpdate.id).where(
                    TelegramUpdate.telegram_update_id == update_id
                )
            )
            if existing_update_id is not None:
                return False

            create_user = (
                insert(User)
                .values(
                    telegram_user_id=telegram_user_id,
                    telegram_chat_id=telegram_chat_id,
                    first_name=first_name,
                    language_code=language_code,
                )
                .on_conflict_do_nothing(index_elements=[User.telegram_user_id])
                .returning(User.id)
            )
            user_id = self._session.scalar(create_user)

            if user_id is None:
                user_id = self._session.scalar(
                    select(User.id).where(User.telegram_user_id == telegram_user_id)
                )

            if user_id is None:
                raise RuntimeError("Could not create or find the Telegram user")

            create_update = (
                insert(TelegramUpdate)
                .values(
                    telegram_update_id=update_id,
                    user_id=user_id,
                    telegram_chat_id=telegram_chat_id,
                    telegram_message_id=telegram_message_id,
                    message_text=text,
                    telegram_sent_at=telegram_sent_at,
                )
                .on_conflict_do_nothing(
                    index_elements=[TelegramUpdate.telegram_update_id]
                )
                .returning(TelegramUpdate.id)
            )
            created_update_id = self._session.scalar(create_update)

        return created_update_id is not None
