import re
from datetime import date
from enum import StrEnum

from pydantic import BaseModel

from chatbot_financial.expense_extractor import (
    ExpenseCandidate,
    ExpenseExtractionResult,
)
from chatbot_financial.expense_processing import (
    ClarificationField,
    ExpenseDraft,
    ProcessingOutcome,
    ProcessingResult,
)
from chatbot_financial.expense_retry import ExpenseRetryReason
from chatbot_financial.sensitive_data_masker import REDACTED, mask_sensitive_data


class ExpenseValidationStatus(StrEnum):
    VALID = "valid"
    NEEDS_CLARIFICATION = "needs_clarification"
    RETRY = "retry"


class ExpenseValidationResult(BaseModel):
    status: ExpenseValidationStatus
    processing_result: ProcessingResult | None = None
    retry_reason_codes: tuple[ExpenseRetryReason, ...] = ()


_CURRENCY_CODE_PATTERN = re.compile(r"[A-Z]{3}")
_MAX_BIGINT = 9_223_372_036_854_775_807


def _has_sensitive_data(candidate: ExpenseCandidate) -> bool:
    text_fields = (candidate.description, candidate.category)
    return any(
        value is not None and (REDACTED in value or mask_sensitive_data(value) != value)
        for value in text_fields
    )


def validate_expense_extraction(
    extraction: ExpenseExtractionResult,
    *,
    reference_date: date,
) -> ExpenseValidationResult:
    retry_reasons: set[ExpenseRetryReason] = set()

    for candidate in extraction.expenses:
        if _has_sensitive_data(candidate):
            retry_reasons.add(ExpenseRetryReason.SENSITIVE_DATA)
        if candidate.amount_cents is not None and not (
            0 < candidate.amount_cents <= _MAX_BIGINT
        ):
            retry_reasons.add(ExpenseRetryReason.INVALID_AMOUNT)
        if _CURRENCY_CODE_PATTERN.fullmatch(candidate.currency_code) is None:
            retry_reasons.add(ExpenseRetryReason.INVALID_CURRENCY_CODE)
        if candidate.expense_date is not None:
            try:
                date.fromisoformat(candidate.expense_date)
            except ValueError:
                retry_reasons.add(ExpenseRetryReason.INVALID_OUTPUT_SCHEMA)

    # Invalid or sensitive model output takes precedence over missing user data.
    if retry_reasons:
        return ExpenseValidationResult(
            status=ExpenseValidationStatus.RETRY,
            retry_reason_codes=tuple(
                sorted(retry_reasons, key=lambda reason: reason.value)
            ),
        )

    expenses: list[ExpenseDraft] = []
    required_clarification_fields: set[ClarificationField] = set()
    for candidate in extraction.expenses:
        amount_cents = candidate.amount_cents
        description = candidate.description
        expense_date_text = candidate.expense_date
        expense_date = (
            date.fromisoformat(expense_date_text)
            if expense_date_text is not None
            else None
        )

        if amount_cents is None:
            required_clarification_fields.add(ClarificationField.AMOUNT)
        if description is None or not description.strip():
            required_clarification_fields.add(ClarificationField.DESCRIPTION)
        if expense_date is None or expense_date > reference_date:
            required_clarification_fields.add(ClarificationField.EXPENSE_DATE)
        if candidate.currency_code != "BRL":
            required_clarification_fields.add(ClarificationField.CURRENCY)

        if (
            amount_cents is None
            or description is None
            or not description.strip()
            or expense_date is None
            or expense_date > reference_date
            or candidate.currency_code != "BRL"
        ):
            continue

        category = (
            candidate.category.strip() if candidate.category is not None else None
        )
        if category is not None and len(category) > 100:
            category = None

        expenses.append(
            ExpenseDraft(
                amount_cents=amount_cents,
                currency_code="BRL",
                description=description.strip(),
                category=category or None,
                expense_date=expense_date,
            )
        )

    if required_clarification_fields:
        return ExpenseValidationResult(
            status=ExpenseValidationStatus.NEEDS_CLARIFICATION,
            processing_result=ProcessingResult(
                outcome=ProcessingOutcome.NEEDS_CLARIFICATION,
                clarification_fields=[
                    field
                    for field in ClarificationField
                    if field in required_clarification_fields
                ],
            ),
        )

    return ExpenseValidationResult(
        status=ExpenseValidationStatus.VALID,
        processing_result=ProcessingResult(
            outcome=ProcessingOutcome.EXPENSES,
            expenses=expenses,
        ),
    )
