from typing import Literal, Protocol, TypedDict, TypeVar, cast

from groq import GroqError
from langchain_core.exceptions import OutputParserException
from langchain_core.language_models import LanguageModelInput
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import Runnable
from langchain_groq import ChatGroq
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel

from chatbot_financial.input_guardrail import (
    INPUT_GUARDRAIL_SYSTEM_PROMPT,
    GuardrailDecision,
    GuardrailReason,
)
from chatbot_financial.sensitive_data_masker import mask_sensitive_data
from chatbot_financial.settings import get_settings


class GuardrailInput(TypedDict):
    message: str


class GuardrailOutput(TypedDict):
    is_allowed: bool
    reason_code: GuardrailReason


class GuardrailState(GuardrailInput, GuardrailOutput):
    pass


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


def input_guardrail_node(state: GuardrailInput) -> GuardrailUpdate:
    try:
        decision = decision_chain.invoke(
            [
                SystemMessage(content=INPUT_GUARDRAIL_SYSTEM_PROMPT),
                HumanMessage(content=state["message"]),
            ]
        )
    except (GroqError, OutputParserException):
        return {
            "is_allowed": False,
            "reason_code": GuardrailReason.MODEL_ERROR,
        }

    return {
        "is_allowed": decision.is_allowed,
        "reason_code": decision.reason_code,
    }


builder: StateGraph[
    GuardrailState,
    None,
    GuardrailInput,
    GuardrailOutput,
] = StateGraph(
    GuardrailState,
    input_schema=GuardrailInput,
    output_schema=GuardrailOutput,
)
# LangGraph's signature includes an unrelated Unknown cache-policy parameter.
builder.add_node(  # pyright: ignore[reportUnknownMemberType]
    "input_guardrail",
    input_guardrail_node,
)
builder.add_edge(START, "input_guardrail")
builder.add_edge("input_guardrail", END)
input_guardrail_graph: Runnable[GuardrailInput, GuardrailOutput] = (
    builder.compile()  # pyright: ignore[reportUnknownMemberType]
)


def main() -> None:
    raw_message = input()
    masked_message = mask_sensitive_data(raw_message)
    result = input_guardrail_graph.invoke({"message": masked_message})
    print(result["is_allowed"])


if __name__ == "__main__":
    main()
