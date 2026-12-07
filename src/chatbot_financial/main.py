from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel

from chatbot_financial.telegram_webhook_controller import (
    router as telegram_router,
)

app = FastAPI(title="Chatbot Financeiro")


class HealthResponse(BaseModel):
    status: Literal["ok"]


@app.get("/", response_model=HealthResponse)
async def root() -> HealthResponse:
    return HealthResponse(status="ok")


app.include_router(telegram_router)
