from typing import Protocol


class MessageRepository(Protocol):
    def save(self, *, chat_id: int, text: str) -> None: ...
