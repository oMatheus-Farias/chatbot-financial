from datetime import date
from enum import StrEnum
from typing import Protocol

from pydantic import BaseModel, Field, model_validator


class ProcessingOutcome(StrEnum):
    EXPENSES = "expenses"
    NO_EXPENSE = "no_expense"
    NEEDS_CLARIFICATION = "needs_clarification"
    BLOCKED = "blocked"
    INTERNAL_ERROR = "internal_error"


class ProcessingStatus(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"


class ReplyStatus(StrEnum):
    NOT_REQUIRED = "not_required"
    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"


class ExpenseDraft(BaseModel):
    amount_cents: int = Field(gt=0)
    currency_code: str = "BRL"
    description: str = Field(min_length=1)
    category: str | None = None
    expense_date: date


def _new_expense_list() -> list[ExpenseDraft]:
    return []


class ProcessingResult(BaseModel):
    outcome: ProcessingOutcome
    expenses: list[ExpenseDraft] = Field(default_factory=_new_expense_list)

    @model_validator(mode="after")
    def validate_expenses(self) -> ProcessingResult:
        if self.outcome is ProcessingOutcome.EXPENSES and not self.expenses:
            raise ValueError("The expenses outcome requires at least one expense")
        if self.outcome is not ProcessingOutcome.EXPENSES and self.expenses:
            raise ValueError("Only the expenses outcome can contain expenses")
        return self


class ExpenseProcessor(Protocol):
    def process(self, *, text: str) -> ProcessingResult: ...


class UnavailableExpenseProcessor:
    """Temporary implementation used until the LangGraph stage is built."""

    def process(self, *, text: str) -> ProcessingResult:
        return ProcessingResult(outcome=ProcessingOutcome.INTERNAL_ERROR)
