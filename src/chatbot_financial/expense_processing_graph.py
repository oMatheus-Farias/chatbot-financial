from datetime import date, datetime
from typing import Literal, Protocol, TypedDict, TypeVar, cast

from groq import GroqError
from langchain_core.exceptions import OutputParserException
from langchain_core.language_models import LanguageModelInput
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import Runnable
from langchain_groq import ChatGroq
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, ValidationError

from chatbot_financial.expense_extractor import (
    ExpenseExtractionResult,
    extract_expenses,
)
from chatbot_financial.expense_output_guardrail import (
    ExpenseOutputGuardrailDecision,
    OutputGuardrailReason,
    review_expense_extraction,
)
from chatbot_financial.expense_processing import (
    ExpenseProcessor,
    ProcessingOutcome,
    ProcessingResult,
)
from chatbot_financial.expense_retry import ExpenseRetryReason
from chatbot_financial.expense_validation import (
    ExpenseValidationResult,
    ExpenseValidationStatus,
    validate_expense_extraction,
)
from chatbot_financial.input_guardrail import (
    INPUT_GUARDRAIL_SYSTEM_PROMPT,
    GuardrailDecision,
    GuardrailReason,
)
from chatbot_financial.sensitive_data_masker import mask_sensitive_data
from chatbot_financial.settings import (
    APP_TIMEZONE,
    get_settings,
    supports_groq_strict_structured_output,
)

InputRoute = Literal["blocked", "internal_error", "expense_extractor"]
ExtractionRoute = Literal[
    "internal_error",
    "no_expense",
    "output_guardrail",
    "retry_gate",
]
OutputReviewRoute = Literal[
    "internal_error",
    "candidate_validator",
    "retry_gate",
]
ValidationRoute = Literal[
    "expenses",
    "needs_clarification",
    "retry_gate",
    "internal_error",
]
RetryRoute = Literal["expense_extractor", "internal_error"]
ExtractorError = Literal["provider_error", "invalid_output"]
OUTPUT_GUARDRAIL_PARSE_ATTEMPTS = 2


class GraphInput(TypedDict):
    message: str
    reference_date: str


class GraphOutput(TypedDict):
    result: ProcessingResult


class GraphState(GraphInput, total=False):
    is_allowed: bool
    input_reason: GuardrailReason
    extraction: ExpenseExtractionResult | None
    extractor_error: ExtractorError | None
    output_decision: ExpenseOutputGuardrailDecision | None
    validation: ExpenseValidationResult | None
    retry_count: int
    retry_reason_codes: tuple[ExpenseRetryReason, ...]
    result: ProcessingResult | None


class GraphUpdate(TypedDict, total=False):
    is_allowed: bool
    input_reason: GuardrailReason
    extraction: ExpenseExtractionResult | None
    extractor_error: ExtractorError | None
    output_decision: ExpenseOutputGuardrailDecision | None
    validation: ExpenseValidationResult | None
    retry_count: int
    retry_reason_codes: tuple[ExpenseRetryReason, ...]
    result: ProcessingResult | None


StructuredOutputT = TypeVar("StructuredOutputT", bound=BaseModel)


class SupportsStructuredOutput(Protocol[StructuredOutputT]):
    def with_structured_output(
        self,
        schema: type[StructuredOutputT],
        *,
        method: Literal["json_schema"],
        strict: bool,
    ) -> Runnable[LanguageModelInput, StructuredOutputT]: ...


settings = get_settings()
model = ChatGroq(
    model=settings.groq_guardrail_model,
    api_key=settings.groq_api_key,
    temperature=0.0,
    timeout=15.0,
    max_retries=0,
)
typed_model = cast(SupportsStructuredOutput[GuardrailDecision], model)
decision_chain = typed_model.with_structured_output(
    GuardrailDecision,
    method="json_schema",
    strict=supports_groq_strict_structured_output(settings.groq_guardrail_model),
)


def input_guardrail_node(state: GraphState) -> GraphUpdate:
    print("[TRACE] graph node=input_guardrail status=started")
    try:
        decision = decision_chain.invoke(
            [
                SystemMessage(content=INPUT_GUARDRAIL_SYSTEM_PROMPT),
                HumanMessage(content=state["message"]),
            ]
        )
    except (GroqError, OutputParserException, ValidationError) as error:
        print(
            "[TRACE] graph node=input_guardrail status=failed "
            f"error_type={type(error).__name__}"
        )
        return {
            "is_allowed": False,
            "input_reason": GuardrailReason.MODEL_ERROR,
        }

    print(
        "[TRACE] graph node=input_guardrail status=completed "
        f"allowed={decision.is_allowed} reason={decision.reason_code.value}"
    )
    return {
        "is_allowed": decision.is_allowed,
        "input_reason": decision.reason_code,
    }


def route_after_input_guardrail(state: GraphState) -> InputRoute:
    if state.get("input_reason") is GuardrailReason.MODEL_ERROR:
        print("[TRACE] graph route=input_guardrail destination=internal_error")
        return "internal_error"
    if not state.get("is_allowed", False):
        print("[TRACE] graph route=input_guardrail destination=blocked")
        return "blocked"
    print("[TRACE] graph route=input_guardrail destination=expense_extractor")
    return "expense_extractor"


def expense_extractor_node(state: GraphState) -> GraphUpdate:
    retry_reason_codes = state.get("retry_reason_codes", ())
    print(
        "[TRACE] graph node=expense_extractor status=started "
        f"retry_reason_codes={[reason.value for reason in retry_reason_codes]}"
    )
    try:
        extraction = extract_expenses(
            message=state["message"],
            reference_date=date.fromisoformat(state["reference_date"]),
            retry_reason_codes=retry_reason_codes,
        )
    except GroqError as error:
        print(
            "[TRACE] graph node=expense_extractor status=failed "
            f"failure=provider_error error_type={type(error).__name__}"
        )
        return {"extractor_error": "provider_error"}
    except (OutputParserException, ValidationError) as error:
        print(
            "[TRACE] graph node=expense_extractor status=failed "
            f"failure=invalid_output error_type={type(error).__name__}"
        )
        return {
            "extractor_error": "invalid_output",
            "retry_reason_codes": (ExpenseRetryReason.INVALID_OUTPUT_SCHEMA,),
        }

    print(
        "[TRACE] graph node=expense_extractor status=completed "
        f"expense_count={len(extraction.expenses)}"
    )
    return {
        "extraction": extraction,
        "extractor_error": None,
        "output_decision": None,
        "validation": None,
        "retry_reason_codes": (),
    }


def route_after_extractor(state: GraphState) -> ExtractionRoute:
    if state.get("extractor_error") == "provider_error":
        print("[TRACE] graph route=expense_extractor destination=internal_error")
        return "internal_error"
    if state.get("extractor_error") == "invalid_output":
        print("[TRACE] graph route=expense_extractor destination=retry_gate")
        return "retry_gate"

    extraction = state.get("extraction")
    if extraction is None:
        print(
            "[TRACE] graph route=expense_extractor destination=internal_error "
            "reason=missing_extraction"
        )
        return "internal_error"
    if not extraction.expenses:
        print("[TRACE] graph route=expense_extractor destination=no_expense")
        return "no_expense"
    print("[TRACE] graph route=expense_extractor destination=output_guardrail")
    return "output_guardrail"


def _retry_reason_for_output_guardrail(
    reason: OutputGuardrailReason,
) -> ExpenseRetryReason:
    mapping = {
        OutputGuardrailReason.UNSUPPORTED_DATA: (
            ExpenseRetryReason.UNSUPPORTED_DATA
        ),
        OutputGuardrailReason.SENSITIVE_DATA: ExpenseRetryReason.SENSITIVE_DATA,
        OutputGuardrailReason.UNSAFE_INSTRUCTION: (
            ExpenseRetryReason.UNSAFE_INSTRUCTION
        ),
    }
    return mapping[reason]


def output_guardrail_node(state: GraphState) -> GraphUpdate:
    extraction = state.get("extraction")
    if extraction is None:
        print(
            "[TRACE] graph node=output_guardrail status=failed "
            "reason=missing_extraction"
        )
        return {
            "result": ProcessingResult(outcome=ProcessingOutcome.INTERNAL_ERROR)
        }

    decision: ExpenseOutputGuardrailDecision | None = None
    attempts = 0
    for attempt in range(1, OUTPUT_GUARDRAIL_PARSE_ATTEMPTS + 1):
        attempts = attempt
        print(
            "[TRACE] graph node=output_guardrail status=started "
            f"attempt={attempt}/{OUTPUT_GUARDRAIL_PARSE_ATTEMPTS}"
        )
        try:
            decision = review_expense_extraction(
                message=state["message"],
                extraction=extraction,
            )
        except OutputParserException as error:
            if attempt < OUTPUT_GUARDRAIL_PARSE_ATTEMPTS:
                print(
                    "[TRACE] graph node=output_guardrail status=retrying "
                    f"failure=output_parse next_attempt={attempt + 1}/"
                    f"{OUTPUT_GUARDRAIL_PARSE_ATTEMPTS} "
                    f"error_type={type(error).__name__}"
                )
                continue

            print(
                "[TRACE] graph node=output_guardrail status=failed "
                "failure=output_parse "
                f"attempts={attempt} error_type={type(error).__name__}"
            )
            return {
                "result": ProcessingResult(
                    outcome=ProcessingOutcome.INTERNAL_ERROR
                )
            }
        except (GroqError, ValidationError) as error:
            print(
                "[TRACE] graph node=output_guardrail status=failed "
                f"failure=provider_or_schema error_type={type(error).__name__}"
            )
            return {
                "result": ProcessingResult(
                    outcome=ProcessingOutcome.INTERNAL_ERROR
                )
            }
        else:
            break

    if decision is None:
        print(
            "[TRACE] graph node=output_guardrail status=failed "
            "reason=missing_decision"
        )
        return {
            "result": ProcessingResult(outcome=ProcessingOutcome.INTERNAL_ERROR)
        }

    update: GraphUpdate = {"output_decision": decision}
    print(
        "[TRACE] graph node=output_guardrail status=completed "
        f"attempts={attempts} "
        f"approved={decision.is_approved} reason={decision.reason_code.value}"
    )
    if not decision.is_approved:
        update["retry_reason_codes"] = (
            _retry_reason_for_output_guardrail(decision.reason_code),
        )
    return update


def route_after_output_guardrail(state: GraphState) -> OutputReviewRoute:
    if state.get("result") is not None:
        print("[TRACE] graph route=output_guardrail destination=internal_error")
        return "internal_error"
    decision = state.get("output_decision")
    if decision is None:
        print(
            "[TRACE] graph route=output_guardrail destination=internal_error "
            "reason=missing_decision"
        )
        return "internal_error"
    if decision.is_approved:
        print("[TRACE] graph route=output_guardrail destination=candidate_validator")
        return "candidate_validator"
    print("[TRACE] graph route=output_guardrail destination=retry_gate")
    return "retry_gate"


def candidate_validator_node(state: GraphState) -> GraphUpdate:
    print("[TRACE] graph node=candidate_validator status=started")
    extraction = state.get("extraction")
    if extraction is None:
        print(
            "[TRACE] graph node=candidate_validator status=failed "
            "reason=missing_extraction"
        )
        return {
            "result": ProcessingResult(
                outcome=ProcessingOutcome.INTERNAL_ERROR
            )
        }

    validation = validate_expense_extraction(
        extraction,
        reference_date=date.fromisoformat(state["reference_date"]),
    )
    processing_result = validation.processing_result
    clarification_fields = (
        [field.value for field in processing_result.clarification_fields]
        if processing_result is not None
        else []
    )
    print(
        "[TRACE] graph node=candidate_validator status=completed "
        f"validation={validation.status.value} "
        f"clarification_fields={clarification_fields} "
        "retry_reason_codes="
        f"{[reason.value for reason in validation.retry_reason_codes]}"
    )
    return {
        "validation": validation,
        "retry_reason_codes": validation.retry_reason_codes,
    }


def route_after_candidate_validation(state: GraphState) -> ValidationRoute:
    validation = state.get("validation")
    if validation is None:
        print("[TRACE] graph route=candidate_validator destination=internal_error")
        return "internal_error"
    if validation.status is ExpenseValidationStatus.RETRY:
        print("[TRACE] graph route=candidate_validator destination=retry_gate")
        return "retry_gate"
    if validation.status is ExpenseValidationStatus.NEEDS_CLARIFICATION:
        print(
            "[TRACE] graph route=candidate_validator "
            "destination=needs_clarification"
        )
        return "needs_clarification"
    print("[TRACE] graph route=candidate_validator destination=expenses")
    return "expenses"


def blocked_node(state: GraphState) -> GraphUpdate:
    print("[TRACE] graph terminal_outcome=blocked")
    return {"result": ProcessingResult(outcome=ProcessingOutcome.BLOCKED)}


def internal_error_node(state: GraphState) -> GraphUpdate:
    print("[TRACE] graph terminal_outcome=internal_error")
    return {"result": ProcessingResult(outcome=ProcessingOutcome.INTERNAL_ERROR)}


def no_expense_node(state: GraphState) -> GraphUpdate:
    print("[TRACE] graph terminal_outcome=no_expense")
    return {"result": ProcessingResult(outcome=ProcessingOutcome.NO_EXPENSE)}


def needs_clarification_node(state: GraphState) -> GraphUpdate:
    print("[TRACE] graph node=needs_clarification status=started")
    validation = state.get("validation")
    if (
        validation is None
        or validation.status is not ExpenseValidationStatus.NEEDS_CLARIFICATION
        or validation.processing_result is None
        or validation.processing_result.outcome
        is not ProcessingOutcome.NEEDS_CLARIFICATION
    ):
        print(
            "[TRACE] graph node=needs_clarification status=failed "
            "reason=inconsistent_validation_state"
        )
        return {
            "result": ProcessingResult(outcome=ProcessingOutcome.INTERNAL_ERROR)
        }

    clarification_fields = [
        field.value for field in validation.processing_result.clarification_fields
    ]
    print(
        "[TRACE] graph terminal_outcome=needs_clarification "
        f"clarification_fields={clarification_fields}"
    )
    return {"result": validation.processing_result}


def expenses_node(state: GraphState) -> GraphUpdate:
    validation = state.get("validation")
    if validation is None or validation.processing_result is None:
        print("[TRACE] graph node=expenses status=failed reason=missing_result")
        return {
            "result": ProcessingResult(
                outcome=ProcessingOutcome.INTERNAL_ERROR
            )
        }
    print(
        "[TRACE] graph terminal_outcome=expenses "
        f"expense_count={len(validation.processing_result.expenses)}"
    )
    return {"result": validation.processing_result}


def retry_gate_node(state: GraphState) -> GraphUpdate:
    retry_count = state.get("retry_count", 0)
    retry_reason_codes = state.get("retry_reason_codes", ())
    if retry_count >= 1:
        print(
            "[TRACE] graph node=retry_gate status=exhausted "
            f"retry_count={retry_count} "
            f"reason_codes={[reason.value for reason in retry_reason_codes]}"
        )
        return {
            "result": ProcessingResult(outcome=ProcessingOutcome.INTERNAL_ERROR)
        }

    print(
        "[TRACE] graph node=retry_gate status=retrying "
        f"retry_count={retry_count + 1} "
        f"reason_codes={[reason.value for reason in retry_reason_codes]}"
    )
    return {
        "retry_count": retry_count + 1,
        "extraction": None,
        "extractor_error": None,
        "output_decision": None,
        "validation": None,
        "result": None,
    }


def route_after_retry_gate(state: GraphState) -> RetryRoute:
    if state.get("result") is not None:
        print("[TRACE] graph route=retry_gate destination=internal_error")
        return "internal_error"
    print("[TRACE] graph route=retry_gate destination=expense_extractor")
    return "expense_extractor"


builder: StateGraph[GraphState, None, GraphInput, GraphOutput] = StateGraph(
    GraphState,
    input_schema=GraphInput,
    output_schema=GraphOutput,
)
builder.add_node(  # pyright: ignore[reportUnknownMemberType]
    "input_guardrail",
    input_guardrail_node,
)
builder.add_node(  # pyright: ignore[reportUnknownMemberType]
    "expense_extractor",
    expense_extractor_node,
)
builder.add_node(  # pyright: ignore[reportUnknownMemberType]
    "output_guardrail",
    output_guardrail_node,
)
builder.add_node(  # pyright: ignore[reportUnknownMemberType]
    "candidate_validator",
    candidate_validator_node,
)
builder.add_node(  # pyright: ignore[reportUnknownMemberType]
    "retry_gate", retry_gate_node
)
builder.add_node(  # pyright: ignore[reportUnknownMemberType]
    "blocked", blocked_node
)
builder.add_node(  # pyright: ignore[reportUnknownMemberType]
    "internal_error", internal_error_node
)
builder.add_node(  # pyright: ignore[reportUnknownMemberType]
    "no_expense", no_expense_node
)
builder.add_node(  # pyright: ignore[reportUnknownMemberType]
    "needs_clarification", needs_clarification_node
)
builder.add_node(  # pyright: ignore[reportUnknownMemberType]
    "expenses", expenses_node
)

builder.add_edge(START, "input_guardrail")
builder.add_conditional_edges(
    "input_guardrail",
    route_after_input_guardrail,
    {
        "blocked": "blocked",
        "internal_error": "internal_error",
        "expense_extractor": "expense_extractor",
    },
)
builder.add_conditional_edges(
    "expense_extractor",
    route_after_extractor,
    {
        "internal_error": "internal_error",
        "no_expense": "no_expense",
        "output_guardrail": "output_guardrail",
        "retry_gate": "retry_gate",
    },
)
builder.add_conditional_edges(
    "output_guardrail",
    route_after_output_guardrail,
    {
        "internal_error": "internal_error",
        "candidate_validator": "candidate_validator",
        "retry_gate": "retry_gate",
    },
)
builder.add_conditional_edges(
    "candidate_validator",
    route_after_candidate_validation,
    {
        "expenses": "expenses",
        "needs_clarification": "needs_clarification",
        "retry_gate": "retry_gate",
        "internal_error": "internal_error",
    },
)
builder.add_conditional_edges(
    "retry_gate",
    route_after_retry_gate,
    {
        "expense_extractor": "expense_extractor",
        "internal_error": "internal_error",
    },
)

for terminal_node in (
    "blocked",
    "internal_error",
    "no_expense",
    "needs_clarification",
    "expenses",
):
    builder.add_edge(terminal_node, END)

expense_processing_graph: Runnable[GraphInput, GraphOutput] = (
    builder.compile()  # pyright: ignore[reportUnknownMemberType]
)


class LangGraphExpenseProcessor:
    def process(self, *, text: str) -> ProcessingResult:
        print("[TRACE] graph processor status=started")
        masked_message = mask_sensitive_data(text)
        reference_date = datetime.now(APP_TIMEZONE).date()
        graph_output = expense_processing_graph.invoke(
            {
                "message": masked_message,
                "reference_date": reference_date.isoformat(),
            }
        )
        result = graph_output["result"]
        print(
            "[TRACE] graph processor status=completed "
            f"outcome={result.outcome.value} "
            f"expense_count={len(result.expenses)} "
            f"clarification_fields="
            f"{[field.value for field in result.clarification_fields]}"
        )
        return result


def main() -> None:
    raw_message = input("Mensagem de despesa: ")
    processor: ExpenseProcessor = LangGraphExpenseProcessor()
    result = processor.process(text=raw_message)
    print(result.model_dump_json(indent=2))


if __name__ == "__main__":
    main()
