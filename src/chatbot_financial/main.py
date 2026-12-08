from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Literal

import httpx
from fastapi import FastAPI
from pydantic import BaseModel

from chatbot_financial.telegram_webhook_controller import (
    router as telegram_router,
)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    http_client = httpx.Client(timeout=httpx.Timeout(10.0, connect=3.0))
    app.state.http_client = http_client
    try:
        yield
    finally:
        http_client.close()


app = FastAPI(title="Chatbot Financeiro", lifespan=lifespan)


class HealthResponse(BaseModel):
    status: Literal["ok"]


@app.get("/", response_model=HealthResponse)
async def root() -> HealthResponse:
    return HealthResponse(status="ok")


app.include_router(telegram_router)
