# Expense Processing Graph

This document records the current design for processing text messages received from Telegram. It is a living architecture overview: update it when the agreed design changes. The synchronous HTTP and persistence contract is specified in [Synchronous Telegram Receipt](synchronous-telegram-receipt.md).

## Scope

The target flow receives Telegram text updates and persists a masked copy before invoking the expense-processing graph synchronously. The graph classifies the input, extracts candidate expenses, and checks the result. The application layer owns persistence of approved expenses and Telegram replies; those side effects are outside the graph. The graph and its agents are being implemented incrementally; until the graph returns safe terminal results, it is exercised through a local runner rather than the webhook.

The graph uses LangGraph for orchestration and LangChain for model integration. Guardrails are dedicated AI agents with narrow responsibilities, supported by deterministic masking, Pydantic validation, and financial business rules. Model agents do not receive database, tool, or secret access. The input guardrail and expense extractor are being implemented incrementally and are currently exercised through a local runner rather than the webhook.

## Current flow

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
        OUTPUT_AGENT["Output guardrail agent: compare result with source message"]
        VALIDATOR["Code validates schema and financial rules"]
        APPROVED{"Output approved?"}
        RETRY{"Is one retry still available?"}
        RESULT{"Result"}
        BLOCKED([END: blocked])
        EXPENSES([END: valid expenses])
        NO_EXPENSE([END: no expense])
        CLARIFICATION([END: needs clarification])
        INTERNAL_ERROR([END: internal error])

        START --> INPUT_AGENT --> INPUT_DECISION
        INPUT_DECISION -->|yes| EXTRACTOR
        INPUT_DECISION -->|no| BLOCKED
        EXTRACTOR --> OUTPUT_AGENT --> VALIDATOR --> APPROVED
        APPROVED -->|yes| RESULT
        APPROVED -->|no or invalid output| RETRY
        RETRY -->|yes, one more attempt| EXTRACTOR
        RETRY -->|no| INTERNAL_ERROR
        RESULT -->|expenses found| EXPENSES
        RESULT -->|none found| NO_EXPENSE
        RESULT -->|unclear| CLARIFICATION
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
- The planned integration invokes the completed graph through the application-level processor contract. Until graph paths produce safe terminal results, the graph is exercised locally and is not wired to the webhook or use case.
- The update moves through `pending`, `processing`, and a terminal status. A separate outcome records whether it contained expenses, no expense, needs clarification, was blocked, or ended with an internal error.
- Updates are claimed atomically. A completed duplicate returns 200 without repeating processing; a fresh in-progress duplicate returns 5xx without starting a concurrent execution; an expired processing claim may be reclaimed atomically on re-delivery.
- The input guardrail rejects out-of-scope or unsafe requests. Recognizable sensitive patterns are masked locally before storage and before model calls.
- The input guardrail permits only expense registration, expense corrections, and incomplete messages with a clear expense signal that may need clarification. Questions about using the chatbot, greetings without an expense, general financial advice, programming, and other unrelated messages are out of scope.
- Prompt manipulation and requests to reveal system instructions are rejected even when combined with a valid expense. Corrections to expense details, such as replacing an earlier amount, are not prompt manipulation.
- The input classifier can accept any language when the expense intent is clear. User-facing replies remain in Brazilian Portuguese.
- The input guardrail returns a boolean and a closed reason code. It does not generate a free-form explanation or chain of thought. A model/provider or schema-validation failure fails closed and is represented separately as an internal guardrail error.
- The first implementation stage validates the input guardrail through a local runner with the minimal graph `START → input_guardrail → END`.
- The next graph stage routes rejected input to `blocked`, routes guardrail/model failures to `internal_error`, and sends permitted input to an expense extractor. It prints the blocked outcome or structured extraction result locally and stops before output review, financial validation, use-case persistence, or Telegram delivery.
- Use-case integration remains deferred until both graph paths return safe terminal results. During that integration stage, the use case must persist the terminal outcome and valid expenses transactionally; print the would-be Telegram reply instead of sending it while this flow is being tested.
- The extractor may return zero, one, or multiple expenses. It must not invent details absent from the message.
- Candidate output passes both output-guardrail review and deterministic schema/business validation.
- There is at most one additional extraction attempt after an invalid or rejected output. A second failure produces a fixed, generic internal-error reply and asks the user to try later.
- Approved expenses are persisted by the application layer, not by graph agents.
- A Telegram update is identified idempotently by its `update_id`.
- A successful terminal outcome and its expenses are committed before attempting the Telegram reply. The webhook returns 200 after that durable result and the reply attempt; a reply-send failure is recorded and does not repeat financial processing.
- A database failure before the initial update is durable, or while committing the terminal outcome, returns 5xx so Telegram can retry. A manual replay command is deferred; recovery after Telegram exhausts its retries is a future operational step.

## Open implementation details

Numeric request and stale-claim time limits will be set when the concrete graph and its model-client timeouts are implemented. The stale threshold must exceed the configured maximum processing duration plus a margin.
