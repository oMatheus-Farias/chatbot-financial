from datetime import date

import pytest

from chatbot_financial.expense_extractor import (
    ExpenseCandidate,
    ExpenseExtractionResult,
)
from chatbot_financial.expense_processing import ProcessingOutcome
from chatbot_financial.expense_retry import ExpenseRetryReason
from chatbot_financial.expense_validation import (
    ExpenseValidationResult,
    ExpenseValidationStatus,
    validate_expense_extraction,
)


def make_candidate(
    *,
    amount_cents: int | None = 1_000,
    currency_code: str = "BRL",
    description: str | None = "café",
    category: str | None = "alimentação",
    expense_date: str | None = "2026-01-19",
) -> ExpenseCandidate:
    return ExpenseCandidate(
        amount_cents=amount_cents,
        currency_code=currency_code,
        description=description,
        category=category,
        expense_date=expense_date,
    )


def validate(candidate: ExpenseCandidate) -> ExpenseValidationResult:
    return validate_expense_extraction(
        ExpenseExtractionResult(expenses=[candidate]),
        reference_date=date(2026, 1, 20),
    )


def test_valid_candidates_become_expense_drafts_in_cents() -> None:
    extraction = ExpenseExtractionResult(
        expenses=[make_candidate(), make_candidate(amount_cents=2_500)]
    )

    result = validate_expense_extraction(
        extraction,
        reference_date=date(2026, 1, 20),
    )

    assert result.status is ExpenseValidationStatus.VALID
    assert result.processing_result is not None
    assert result.processing_result.outcome is ProcessingOutcome.EXPENSES
    assert [expense.amount_cents for expense in result.processing_result.expenses] == [
        1_000,
        2_500,
    ]


@pytest.mark.parametrize(
    "candidate",
    [
        make_candidate(amount_cents=None),
        make_candidate(description=None),
        make_candidate(description="  "),
        make_candidate(expense_date=None),
    ],
)
def test_incomplete_candidate_needs_clarification(
    candidate: ExpenseCandidate,
) -> None:
    result = validate(candidate)

    assert result.status is ExpenseValidationStatus.NEEDS_CLARIFICATION
    assert result.processing_result is not None
    assert result.processing_result.outcome is ProcessingOutcome.NEEDS_CLARIFICATION
    assert result.processing_result.expenses == []


def test_incomplete_candidate_discards_the_whole_batch() -> None:
    extraction = ExpenseExtractionResult(
        expenses=[make_candidate(), make_candidate(description=None)]
    )

    result = validate_expense_extraction(
        extraction,
        reference_date=date(2026, 1, 20),
    )

    assert result.status is ExpenseValidationStatus.NEEDS_CLARIFICATION
    assert result.processing_result is not None
    assert result.processing_result.expenses == []


def test_non_brl_currency_needs_clarification_without_conversion() -> None:
    result = validate(make_candidate(currency_code="USD"))

    assert result.status is ExpenseValidationStatus.NEEDS_CLARIFICATION
    assert result.processing_result is not None
    assert result.processing_result.expenses == []


def test_malformed_currency_code_requests_one_retry() -> None:
    result = validate(make_candidate(currency_code="BR"))

    assert result.status is ExpenseValidationStatus.RETRY
    assert ExpenseRetryReason.INVALID_CURRENCY_CODE in result.retry_reason_codes


def test_future_expense_date_needs_clarification() -> None:
    result = validate(make_candidate(expense_date="2026-01-21"))

    assert result.status is ExpenseValidationStatus.NEEDS_CLARIFICATION


@pytest.mark.parametrize("amount_cents", [0, -1])
def test_non_positive_amount_requests_one_retry(amount_cents: int) -> None:
    result = validate(make_candidate(amount_cents=amount_cents))

    assert result.status is ExpenseValidationStatus.RETRY
    assert ExpenseRetryReason.INVALID_AMOUNT in result.retry_reason_codes


def test_amount_outside_postgres_bigint_range_requests_one_retry() -> None:
    result = validate(
        make_candidate(amount_cents=9_223_372_036_854_775_808)
    )

    assert result.status is ExpenseValidationStatus.RETRY
    assert ExpenseRetryReason.INVALID_AMOUNT in result.retry_reason_codes


def test_category_over_database_limit_is_omitted() -> None:
    result = validate(make_candidate(category="a" * 101))

    assert result.status is ExpenseValidationStatus.VALID
    assert result.processing_result is not None
    assert result.processing_result.expenses[0].category is None


@pytest.mark.parametrize(
    "sensitive_value",
    ["CPF 123.456.789-00", "[DADO SENSÍVEL REMOVIDO]"],
)
def test_sensitive_data_in_candidate_requests_one_retry(
    sensitive_value: str,
) -> None:
    result = validate(make_candidate(description=sensitive_value))

    assert result.status is ExpenseValidationStatus.RETRY
    assert ExpenseRetryReason.SENSITIVE_DATA in result.retry_reason_codes


def test_invalid_sensitive_output_takes_priority_over_incomplete_data() -> None:
    result = validate(
        make_candidate(amount_cents=None, description="CPF 123.456.789-00")
    )

    assert result.status is ExpenseValidationStatus.RETRY
    assert ExpenseRetryReason.SENSITIVE_DATA in result.retry_reason_codes
