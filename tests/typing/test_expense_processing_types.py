from datetime import date
from typing import assert_type

from chatbot_financial.expense_processing import (
    ExpenseDraft,
    ProcessingOutcome,
    ProcessingResult,
)


def test_processing_result_expenses_have_concrete_type() -> None:
    result = ProcessingResult(outcome=ProcessingOutcome.NO_EXPENSE)

    assert_type(result.expenses, list[ExpenseDraft])


def test_processing_results_do_not_share_default_expenses() -> None:
    first = ProcessingResult(outcome=ProcessingOutcome.NO_EXPENSE)
    second = ProcessingResult(outcome=ProcessingOutcome.NO_EXPENSE)

    first.expenses.append(
        ExpenseDraft(
            amount_cents=1200,
            description="lunch",
            expense_date=date(2026, 12, 7),
        )
    )

    assert second.expenses == []
