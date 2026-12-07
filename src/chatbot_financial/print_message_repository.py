class PrintMessageRepository:
    def save(self, *, chat_id: int, text: str) -> None:
        print(f"[DB simulada] Salvando mensagem do chat {chat_id}: {text!r}")
