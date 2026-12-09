# Expense Processing Graph

This document records the current design for processing text messages received from Telegram. It is a living architecture overview: update it when the agreed design changes. The synchronous HTTP and persistence contract is specified in [Synchronous Telegram Receipt](synchronous-telegram-receipt.md).

## Scope

The target flow receives Telegram text updates and persists a masked copy before invoking the expense-processing graph synchronously. The graph classifies the input, extracts candidate expenses, and checks the result. The application layer owns persistence of approved expenses and Telegram replies; those side effects are outside the graph. The graph is being completed in stages and is exercised through a local runner until the next integration stage connects its processor to the use case.

The graph uses LangGraph for orchestration and LangChain for model integration. Guardrails are dedicated AI agents with narrow responsibilities, supported by deterministic masking, Pydantic validation, and financial business rules. Model agents do not receive database, tool, or secret access. The input guardrail, extractor, and output guardrail run through a local runner; the application dependency remains disconnected until the integration stage.

## Target graph flow

```mermaid
flowchart TD
    subgraph API["Synchronous receipt"]
        TG["Telegram sends update"]
        CTRL["Controller validates webhook secret, text, and private chat"]
        MASK["Mask recognizable sensitive data locally"]
        SAVE["Repository saves user and masked update as pending"]
        CLAIM["Use case atomically claims update as processing"]
        RECLAIM["Atomically reclaim stale processing update"]

        TG --> CTRL --> MASK --> SAVE --> CLAIM
    end

    CLAIM --> START
    RECLAIM --> START

    subgraph GRAPH["LangGraph"]
        START([START])
        INPUT_AGENT["Input guardrail agent: scope, manipulation, and sensitivity"]
        INPUT_DECISION{"Input allowed?"}
        EXTRACTOR["Extractor agent: LangChain and Pydantic structured output"]
        EXTRACT_ROUTE{"Extraction result"}
        OUTPUT_AGENT["Output guardrail: grounding, privacy, instruction safety"]
        VALIDATOR["Deterministic privacy and financial validation"]
        RETRY{"Correctable rejection or invalid output?"}
        RETRY_COUNT{"One retry available?"}
        BLOCKED([END: blocked])
        EXPENSES([END: valid expenses])
        NO_EXPENSE([END: no expense])
        CLARIFICATION([END: needs clarification])
        INTERNAL_ERROR([END: internal error])

        START --> INPUT_AGENT --> INPUT_DECISION
        INPUT_DECISION -->|yes| EXTRACTOR
        INPUT_DECISION -->|no| BLOCKED
        INPUT_AGENT -.->|model/provider error| INTERNAL_ERROR
        EXTRACTOR --> EXTRACT_ROUTE
        EXTRACT_ROUTE -->|provider error| INTERNAL_ERROR
        EXTRACT_ROUTE -->|empty list| NO_EXPENSE
        EXTRACT_ROUTE -->|invalid structured output| RETRY
        EXTRACT_ROUTE -->|one or more candidates| OUTPUT_AGENT
        OUTPUT_AGENT -->|model/provider error| INTERNAL_ERROR
        OUTPUT_AGENT -->|rejected| RETRY
        OUTPUT_AGENT -->|approved| VALIDATOR
        VALIDATOR -->|unsafe or invalid| RETRY
        VALIDATOR -->|incomplete, future date, or non-BRL| CLARIFICATION
        VALIDATOR -->|all candidates valid| EXPENSES
        RETRY --> RETRY_COUNT
        RETRY_COUNT -->|yes| EXTRACTOR
        RETRY_COUNT -->|no| INTERNAL_ERROR
    end

    BLOCKED --> APPLICATION
    EXPENSES --> APPLICATION
    NO_EXPENSE --> APPLICATION
    CLARIFICATION --> APPLICATION
    INTERNAL_ERROR --> APPLICATION

    APPLICATION["Use case stores outcome and valid expenses in one transaction"]
    APPLICATION --> TELEGRAM_REPLY["Attempt Telegram reply when applicable"]
    TELEGRAM_REPLY --> DELIVERY["Record reply delivery status"]
    DELIVERY --> ACK["Controller returns HTTP 200 to webhook"]

    SAVE -.->|database failure| HTTP_ERROR["Return HTTP 5xx to Telegram"]
    CLAIM -.->|duplicate completed update| ACK
    CLAIM -.->|duplicate actively processing| RETRY_HTTP["Return HTTP 5xx; do not process concurrently"]
    CLAIM -.->|stale processing update| RECLAIM
    APPLICATION -.->|outcome or expense persistence failure| HTTP_ERROR
    DELIVERY -.->|reply send failed; outcome is durable| ACK
```

## Agreed behavior

- The graph runs synchronously as part of webhook processing; no separate queue or worker is part of this stage.
- The completed graph returns a `ProcessingResult` through a `LangGraphExpenseProcessor` adapter. The adapter is exercised locally; `dependencies.py` continues using `UnavailableExpenseProcessor` until the following integration stage.
- The update moves through `pending`, `processing`, and a terminal status. A separate outcome records whether it contained expenses, no expense, needs clarification, was blocked, or ended with an internal error.
- Updates are claimed atomically. A completed duplicate returns 200 without repeating processing; a fresh in-progress duplicate returns 5xx without starting a concurrent execution; an expired processing claim may be reclaimed atomically on re-delivery.
- The input guardrail rejects out-of-scope or unsafe requests. Recognizable sensitive patterns are masked locally before storage and before model calls.
- The input guardrail permits new expense registrations and incomplete messages with a clear expense signal that may need clarification. Questions about using the chatbot, greetings without an expense, general financial advice, programming, and other unrelated messages are out of scope.
- Editing, deleting, or replacing a previously registered expense is out of scope until a dedicated correction flow can load and identify that expense. Such messages must not be recorded as new expenses.
- Prompt manipulation and requests to reveal system instructions are rejected even when combined with a valid expense.
- The input classifier can accept any language when the expense intent is clear. User-facing replies remain in Brazilian Portuguese.
- The input guardrail returns a boolean and a closed reason code. It does not generate a free-form explanation or chain of thought. A model/provider or schema-validation failure fails closed and is represented separately as an internal guardrail error.
- The first implementation stage validates the input guardrail through a local runner with the minimal graph `START → input_guardrail → END`.
- The extractor may return zero, one, or multiple expense candidates. It must not invent details absent from the masked message. A zero-candidate result becomes `no_expense` without calling the output guardrail.
- The output guardrail receives the masked source message and all candidates. Its structured response is limited to `is_approved` and a closed reason code; it checks grounding, sensitive-data reproduction, and signs that an instruction attack influenced the extraction. It does not produce user-facing prose or chain of thought.
- Deterministic code rechecks recognizable sensitive patterns and validates required expense fields and financial rules. Only BRL is supported while amounts are represented as cents; another valid currency becomes `needs_clarification` rather than being converted.
- If any candidate in a multi-expense message is incomplete, the full message becomes `needs_clarification` and no candidates are returned for persistence. Required fields are a positive amount, a non-empty description, and an expense date. Category is optional. A missing or future date and a non-BRL currency also require clarification.
- A corrected extraction can be attempted once after output-guardrail rejection or correctable structured/deterministic invalid output. The retry receives only closed reason codes, never free-form model feedback or the previous raw output. An `OutputParserException` from the output guardrail is retried once with the same masked message and candidates; a second parse failure becomes `internal_error`. Provider/time-out failures and Pydantic schema-validation failures remain terminal.
- The graph returns one of `expenses`, `no_expense`, `needs_clarification`, `blocked`, or `internal_error` as a `ProcessingResult`. For `needs_clarification`, it also returns closed clarification details (amount, description, expense date, or currency) derived by deterministic validation; it does not return free-form model text. It does not persist anything, update message status, or send a Telegram message.
- The final integration stage connects `LangGraphExpenseProcessor` to the use case and Telegram webhook, persists approved expenses and terminal outcomes, and sends the resulting short Portuguese reply through Telegram. Expense confirmations list each persisted amount, description, and date. Clarification replies name the closed set of details the user must provide. Reply delivery is recorded as `sent` or `failed` according to the Telegram API attempt.
- Approved expenses are persisted by the application layer, not by graph agents.
- A Telegram update is identified idempotently by its `update_id`.
- A successful terminal outcome and its expenses are committed before attempting the Telegram reply. The webhook returns 200 after that durable result and the reply attempt; a reply-send failure is recorded and does not repeat financial processing.
- A database failure before the initial update is durable, or while committing the terminal outcome, returns 5xx so Telegram can retry. A manual replay command is deferred; recovery after Telegram exhausts its retries is a future operational step.

## Model calls and operational limits

A typical allowed message invokes the input guardrail, extractor, and output guardrail. An output-guardrail parse failure may add one call to that guardrail. A rejected candidate or correctable invalid extraction may add one extractor call and another output-guardrail invocation; each such guardrail invocation has its own single parse retry. The maximum for an allowed update is seven model calls. Provider failures do not trigger retries. The recommended configuration uses `qwen/qwen3.8-27b` for both guardrails and `openai/gpt-oss-20b` for extraction. Guardrails share `GROQ_GUARDRAIL_MODEL`; extraction uses `GROQ_EXTRACTOR_MODEL`. Both guardrails use strict structured output when the selected model supports it.

Groq's published Developer-plan table lists a lower request rate for `openai/gpt-oss-safeguard-20b` than for Qwen and GPT-OSS 20B. Exact limits vary by account and tier, so check the account's Limits page and billing status before running batches. Provider failures remain terminal and `max_retries=0` prevents hidden client retries. See [Groq Structured Outputs](https://console.groq.com/docs/structured-outputs) and [Groq Rate Limits](https://console.groq.com/docs/rate-limits).

The synchronous webhook and stale-claim timeout remain governed by [Synchronous Telegram Receipt](synchronous-telegram-receipt.md). The graph stays outside that request flow until the next integration stage.
