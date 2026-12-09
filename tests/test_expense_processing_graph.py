import os
from datetime import date

import pytest
from groq import GroqError
from langchain_core.exceptions import OutputParserException
from langchain_core.messages import BaseMessage

os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+psycopg://test:test@localhost/test",
)
os.environ.setdefault("TELEGRAM_BOT_TOKEN", "test-token")
os.environ.setdefault("TELEGRAM_WEBHOOK_SECRET", "test-secret")
os.environ.setdefault("GROQ_API_KEY", "test-groq-key")

from chatbot_financial.expense_extractor import (  # noqa: E402
    ExpenseCandidate,
    ExpenseExtractionResult,
)
from chatbot_financial.expense_output_guardrail import (  # noqa: E402
    ExpenseOutputGuardrailDecision,
    OutputGuardrailReason,
)
from chatbot_financial.expense_processing import (  # noqa: E402
    ProcessingOutcome,
    ProcessingResult,
)
from chatbot_financial.expense_retry import ExpenseRetryReason  # noqa: E402
from chatbot_financial.input_guardrail import (  # noqa: E402
    GuardrailDecision,
    GuardrailReason,
)
from chatbot_financial.expense_processing_graph import (  # noqa: E402
    GraphInput,
    GraphOutput,
    LangGraphExpenseProcessor,
)
from chatbot_financial.sensitive_data_masker import REDACTED  # noqa: E402
import chatbot_financial.expense_processing_graph as graph_module  # noqa: E402


class FakeDecisionChain:
    def __init__(self, decision: GuardrailDecision | Exception) -> None:
        self.decision = decision

    def invoke(self, messages: list[BaseMessage]) -> GuardrailDecision:
        if isinstance(self.decision, Exception):
            raise self.decision
        return self.decision


def make_candidate(*, expense_date: str | None = "2026-01-19") -> ExpenseCandidate:
    return ExpenseCandidate(
        amount_cents=1_000,
        currency_code="BRL",
        description="café",
        category="alimentação",
        expense_date=expense_date,
    )


def make_input() -> GraphInput:
    return {
        "message": "Gastei R$ 10 no café.",
        "reference_date": "2026-01-20",
    }


class CapturingGraph:
    def __init__(self) -> None:
        self.message: str | None = None

    def invoke(self, graph_input: GraphInput) -> GraphOutput:
        self.message = graph_input["message"]
        return {
            "result": ProcessingResult(outcome=ProcessingOutcome.NO_EXPENSE)
        }


def empty_extraction(
    *,
    message: str,
    reference_date: date,
    retry_reason_codes: tuple[ExpenseRetryReason, ...] = (),
) -> ExpenseExtractionResult:
    return ExpenseExtractionResult(expenses=[])


def one_expense_extraction(
    *,
    message: str,
    reference_date: date,
    retry_reason_codes: tuple[ExpenseRetryReason, ...] = (),
) -> ExpenseExtractionResult:
    return ExpenseExtractionResult(expenses=[make_candidate()])


def incomplete_expense_extraction(
    *,
    message: str,
    reference_date: date,
    retry_reason_codes: tuple[ExpenseRetryReason, ...] = (),
) -> ExpenseExtractionResult:
    return ExpenseExtractionResult(
        expenses=[make_candidate(expense_date=None)]
    )


def allowed_input_decision() -> GuardrailDecision:
    return GuardrailDecision(
        is_allowed=True,
        reason_code=GuardrailReason.EXPENSE,
    )


def approved_output_decision() -> ExpenseOutputGuardrailDecision:
    return ExpenseOutputGuardrailDecision(
        is_approved=True,
        reason_code=OutputGuardrailReason.APPROVED,
    )


def rejected_output_decision() -> ExpenseOutputGuardrailDecision:
    return ExpenseOutputGuardrailDecision(
        is_approved=False,
        reason_code=OutputGuardrailReason.UNSUPPORTED_DATA,
    )


def approve_extraction(
    *,
    message: str,
    extraction: ExpenseExtractionResult,
) -> ExpenseOutputGuardrailDecision:
    return approved_output_decision()


def reject_extraction(
    *,
    message: str,
    extraction: ExpenseExtractionResult,
) -> ExpenseOutputGuardrailDecision:
    return rejected_output_decision()


def test_rejected_input_ends_as_blocked_without_extracting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        graph_module,
        "decision_chain",
        FakeDecisionChain(
            GuardrailDecision(
                is_allowed=False,
                reason_code=GuardrailReason.OUT_OF_SCOPE,
            )
        ),
    )

    def fail_if_called(
        *,
        message: str,
        reference_date: date,
        retry_reason_codes: tuple[ExpenseRetryReason, ...] = (),
    ) -> ExpenseExtractionResult:
        raise AssertionError("the extractor must not run for blocked input")

    monkeypatch.setattr(graph_module, "extract_expenses", fail_if_called)

    output = graph_module.expense_processing_graph.invoke(make_input())

    assert output["result"].outcome is ProcessingOutcome.BLOCKED


def test_processor_masks_cpf_and_phone_before_graph_execution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    graph = CapturingGraph()
    monkeypatch.setattr(graph_module, "expense_processing_graph", graph)

    result = LangGraphExpenseProcessor().process(
        text=(
            "Gastei R$ 40 no mercado. CPF 123.456.789-00; "
            "meu telefone é (11) 98765-4321."
        )
    )

    assert result.outcome is ProcessingOutcome.NO_EXPENSE
    assert graph.message is not None
    assert "123.456.789-00" not in graph.message
    assert "(11) 98765-4321" not in graph.message
    assert graph.message.count(REDACTED) == 2


def test_input_guardrail_failure_ends_as_internal_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        graph_module,
        "decision_chain",
        FakeDecisionChain(OutputParserException("simulated parser error")),
    )

    output = graph_module.expense_processing_graph.invoke(make_input())

    assert output["result"].outcome is ProcessingOutcome.INTERNAL_ERROR


def test_empty_extraction_ends_as_no_expense(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        graph_module, "decision_chain", FakeDecisionChain(allowed_input_decision())
    )
    monkeypatch.setattr(
        graph_module,
        "extract_expenses",
        empty_extraction,
    )

    def fail_if_called(**kwargs: object) -> ExpenseOutputGuardrailDecision:
        raise AssertionError("the output guardrail must skip an empty extraction")

    monkeypatch.setattr(graph_module, "review_expense_extraction", fail_if_called)

    output = graph_module.expense_processing_graph.invoke(make_input())

    assert output["result"].outcome is ProcessingOutcome.NO_EXPENSE


def test_extractor_provider_error_ends_as_internal_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        graph_module, "decision_chain", FakeDecisionChain(allowed_input_decision())
    )

    def fail_extraction(
        *,
        message: str,
        reference_date: date,
        retry_reason_codes: tuple[ExpenseRetryReason, ...] = (),
    ) -> ExpenseExtractionResult:
        raise GroqError("simulated provider error")

    monkeypatch.setattr(graph_module, "extract_expenses", fail_extraction)

    output = graph_module.expense_processing_graph.invoke(make_input())

    assert output["result"].outcome is ProcessingOutcome.INTERNAL_ERROR


def test_output_guardrail_failure_ends_as_internal_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        graph_module, "decision_chain", FakeDecisionChain(allowed_input_decision())
    )
    monkeypatch.setattr(
        graph_module,
        "extract_expenses",
        one_expense_extraction,
    )

    def fail_review(
        *,
        message: str,
        extraction: ExpenseExtractionResult,
    ) -> ExpenseOutputGuardrailDecision:
        raise OutputParserException("simulated parser error")

    monkeypatch.setattr(graph_module, "review_expense_extraction", fail_review)

    output = graph_module.expense_processing_graph.invoke(make_input())

    assert output["result"].outcome is ProcessingOutcome.INTERNAL_ERROR


def test_safe_incomplete_extraction_needs_clarification(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        graph_module, "decision_chain", FakeDecisionChain(allowed_input_decision())
    )
    monkeypatch.setattr(
        graph_module,
        "extract_expenses",
        incomplete_expense_extraction,
    )
    monkeypatch.setattr(
        graph_module,
        "review_expense_extraction",
        approve_extraction,
    )

    output = graph_module.expense_processing_graph.invoke(make_input())

    assert output["result"].outcome is ProcessingOutcome.NEEDS_CLARIFICATION
    assert output["result"].expenses == []


def test_output_rejection_retries_extractor_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        graph_module, "decision_chain", FakeDecisionChain(allowed_input_decision())
    )
    extraction_calls = 0
    review_decisions = [rejected_output_decision(), approved_output_decision()]

    def extract(
        *,
        message: str,
        reference_date: date,
        retry_reason_codes: tuple[ExpenseRetryReason, ...] = (),
    ) -> ExpenseExtractionResult:
        nonlocal extraction_calls
        extraction_calls += 1
        return ExpenseExtractionResult(expenses=[make_candidate()])

    def review(
        *,
        message: str,
        extraction: ExpenseExtractionResult,
    ) -> ExpenseOutputGuardrailDecision:
        return review_decisions.pop(0)

    monkeypatch.setattr(graph_module, "extract_expenses", extract)
    monkeypatch.setattr(graph_module, "review_expense_extraction", review)

    output = graph_module.expense_processing_graph.invoke(make_input())

    assert extraction_calls == 2
    assert output["result"].outcome is ProcessingOutcome.EXPENSES
    assert len(output["result"].expenses) == 1


def test_second_output_rejection_ends_as_internal_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        graph_module, "decision_chain", FakeDecisionChain(allowed_input_decision())
    )
    extraction_calls = 0

    def extract(
        *,
        message: str,
        reference_date: date,
        retry_reason_codes: tuple[ExpenseRetryReason, ...] = (),
    ) -> ExpenseExtractionResult:
        nonlocal extraction_calls
        extraction_calls += 1
        return ExpenseExtractionResult(expenses=[make_candidate()])

    monkeypatch.setattr(graph_module, "extract_expenses", extract)
    monkeypatch.setattr(
        graph_module,
        "review_expense_extraction",
        reject_extraction,
    )

    output = graph_module.expense_processing_graph.invoke(make_input())

    assert extraction_calls == 2
    assert output["result"].outcome is ProcessingOutcome.INTERNAL_ERROR
