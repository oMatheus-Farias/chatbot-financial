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
from chatbot_financial.input_guardrail import (
    INPUT_GUARDRAIL_SYSTEM_PROMPT,
    GuardrailDecision,
    GuardrailReason,
)
from chatbot_financial.sensitive_data_masker import mask_sensitive_data
from chatbot_financial.settings import APP_TIMEZONE, get_settings

GraphOutcome = Literal["blocked", "internal_error", "extracted"]


class GraphInput(TypedDict):
    message: str
    reference_date: str


class GraphOutput(TypedDict, total=False):
    outcome: GraphOutcome
    extraction: ExpenseExtractionResult


class GraphState(GraphInput, GraphOutput):
    is_allowed: bool
    reason_code: GuardrailReason


class GuardrailUpdate(TypedDict):
    is_allowed: bool
    reason_code: GuardrailReason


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
    strict=settings.groq_guardrail_model == "openai/gpt-oss-20b",
)


def input_guardrail_node(state: GraphState) -> GuardrailUpdate:
    try:
        decision = decision_chain.invoke(
            [
                SystemMessage(content=INPUT_GUARDRAIL_SYSTEM_PROMPT),
                HumanMessage(content=state["message"]),
            ]
        )
    except GroqError, OutputParserException, ValidationError:
        return {
            "is_allowed": False,
            "reason_code": GuardrailReason.MODEL_ERROR,
        }

    return {
        "is_allowed": decision.is_allowed,
        "reason_code": decision.reason_code,
    }


def route_after_input_guardrail(state: GraphState) -> GraphOutcome:
    if state["reason_code"] is GuardrailReason.MODEL_ERROR:
        return "internal_error"
    if not state["is_allowed"]:
        return "blocked"
    return "extracted"


def blocked_node(state: GraphState) -> GraphOutput:
    return {"outcome": "blocked"}


def internal_error_node(state: GraphState) -> GraphOutput:
    return {"outcome": "internal_error"}


def expense_extractor_node(state: GraphState) -> GraphOutput:
    try:
        extraction = extract_expenses(
            message=state["message"],
            reference_date=date.fromisoformat(state["reference_date"]),
        )
    except GroqError, OutputParserException, ValidationError:
        return {"outcome": "internal_error"}

    return {
        "outcome": "extracted",
        "extraction": extraction,
    }


builder: StateGraph[
    GraphState,
    None,
    GraphInput,
    GraphOutput,
] = StateGraph(
    GraphState,
    input_schema=GraphInput,
    output_schema=GraphOutput,
)
# LangGraph's signature includes an unrelated Unknown cache-policy parameter.
builder.add_node(  # pyright: ignore[reportUnknownMemberType]
    "input_guardrail",
    input_guardrail_node,
)
builder.add_node(  # pyright: ignore[reportUnknownMemberType]
    "blocked",
    blocked_node,
)
builder.add_node(  # pyright: ignore[reportUnknownMemberType]
    "internal_error",
    internal_error_node,
)
builder.add_node(  # pyright: ignore[reportUnknownMemberType]
    "expense_extractor",
    expense_extractor_node,
)
builder.add_edge(START, "input_guardrail")
builder.add_conditional_edges(
    "input_guardrail",
    route_after_input_guardrail,
    {
        "blocked": "blocked",
        "internal_error": "internal_error",
        "extracted": "expense_extractor",
    },
)
builder.add_edge("blocked", END)
builder.add_edge("internal_error", END)
builder.add_edge("expense_extractor", END)
expense_processing_graph: Runnable[GraphInput, GraphOutput] = builder.compile()  # pyright: ignore[reportUnknownMemberType]


def main() -> None:
    raw_message = input("Mensagem de despesa: ")
    masked_message = mask_sensitive_data(raw_message)
    reference_date = datetime.now(APP_TIMEZONE).date()
    result = expense_processing_graph.invoke(
        {
            "message": masked_message,
            "reference_date": reference_date.isoformat(),
        }
    )

    outcome = result.get("outcome")
    if outcome in {"blocked", "internal_error"}:
        print(outcome)
        return

    extraction = result.get("extraction")
    if extraction is None:
        print("internal_error")
        return

    print(extraction.model_dump_json(indent=2))


if __name__ == "__main__":
    main()
