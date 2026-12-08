# Synchronous Telegram Receipt

This design describes how the webhook receives a Telegram text update, invokes the future expense-processing graph synchronously, stores the result, and replies to the user. It complements [Expense Processing Graph](expense-processing-graph.md).

## Intent

Process one supported Telegram text update in a single HTTP request while preserving durable input, avoiding duplicate expenses, and giving Telegram a useful HTTP acknowledgment for retryable failures.

## Goals

- Keep the existing Controller → Use Case → Repository organization.
- Persist the user and a locally masked Telegram update before calling any model.
- Invoke a typed application-level processing contract synchronously. Implementing LangGraph agents and model integration is a separate later objective.
- Make update claiming, outcome persistence, and expense persistence safe against duplicate webhook deliveries.
- Attempt a Telegram reply before acknowledging a terminal result.
- Record processing outcome and reply-delivery status separately.

## Non-goals

- Implement the LangGraph, guardrail agents, prompts, or model provider.
- Add a queue, worker, FastAPI `BackgroundTasks`, public administrative endpoint, or manual replay command.
- Process non-text messages or group chats.
- Guarantee automatic recovery after Telegram exhausts its webhook retries. A manual replay mechanism is deferred to a future objective.

## Approaches considered

1. **Synchronous processing in the webhook (chosen):** persist the update, invoke the application processor, persist the result, attempt the reply, then acknowledge. This keeps the study project’s flow direct and easy to trace, while requiring bounded execution time, explicit status, and idempotency.
2. **Queue and worker:** persist then acknowledge quickly, with processing in a separate worker. This improves isolation from webhook time limits but adds infrastructure and operational concepts that are out of scope for now.
3. **FastAPI background task:** acknowledge and continue work in the API process. This avoids a queue but does not provide durable work recovery if the process stops, so it does not meet the durability goal.

## Agreed processing flow

1. The Controller validates the Telegram webhook secret and accepts only text messages from private chats. Unsupported update types continue to return 200 without being stored.
2. Recognizable sensitive data is masked locally before the update is persisted or passed to the processor.
3. In one database transaction, the Repository creates the user if needed and inserts the Telegram update in `pending` state. The unique Telegram `update_id` remains the idempotency key.
4. The Use Case claims the update atomically as `processing` and records when processing began. No database transaction remains open during graph or Telegram API calls.
5. The Use Case calls a typed application-level expense processor with the persisted update identity and masked text. The future LangGraph implementation will satisfy this contract; it is not part of this stage.
6. In one transaction, the Use Case persists approved expenses, the terminal processing outcome, and the completed processing status. Expenses and outcome must commit together.
7. If a reply is required, the Use Case attempts to send it through a Telegram client and records delivery as `sent` or `failed`. The reply content and model diagnostics must not expose secrets or unmasked sensitive data.
8. The Controller returns 200 after the terminal result is durable and the reply attempt has completed. If the reply attempt fails, the update remains completed and financial processing is not repeated.

## Update lifecycle and duplicate delivery

Processing status and graph outcome are separate concepts.

- Processing status: `pending`, `processing`, `completed`, or `failed`.
- Terminal outcome: `expenses`, `no_expense`, `needs_clarification`, `blocked`, or `internal_error`.
- Reply delivery status: `not_required`, `pending`, `sent`, or `failed`.

The Repository must atomically claim an update before processing it. `failed` means an attempt ended without a terminal graph outcome and may be claimed again on a delivery. If an unexpected processor or persistence failure occurs, the application attempts to mark the update `failed` in a short transaction and returns 5xx; if the database is unavailable, the update may remain `processing` and is recoverable after the stale threshold. A completed duplicate returns 200 without rerunning the graph or sending another reply. A duplicate that finds a fresh `processing` claim returns 5xx without starting a concurrent execution. A claim older than the configured stale threshold can be reclaimed by one delivery using an atomic status-and-timestamp condition. The threshold must exceed the maximum end-to-end processing time, including the allowed graph retry and Telegram send timeout, plus a margin.

Telegram retries webhook requests that do not receive a 2xx response, but its documentation describes the number of attempts only as a reasonable number. If retries are exhausted, the update remains stored; manual recovery is intentionally deferred.

## HTTP and failure behavior

| Situation | Webhook behavior |
|---|---|
| Invalid webhook secret | Return 403. |
| Unsupported update (not private text) | Return 200 without storing it. |
| Database failure before user/update persistence | Return 5xx. |
| New supported update | Persist it, process synchronously, commit terminal outcome, attempt reply, then return 200. |
| Duplicate already completed | Return 200 without repeating side effects. |
| Duplicate actively processing | Return 5xx; do not process concurrently. |
| Stale processing claim | Atomically reclaim it and continue. |
| Graph returns its terminal `internal_error` outcome | Persist that outcome, attempt the fixed generic retry-later reply, and return 200. |
| Unexpected processor or persistence failure before a terminal outcome | Attempt to mark the update `failed` and return 5xx; if status persistence also fails, leave it for stale-claim recovery. |
| Database failure committing expenses or terminal outcome | Return 5xx; retain the update for Telegram re-delivery and stale-claim recovery. |
| Telegram reply send fails after result commit | Record `failed`, keep processing completed, and return 200. Do not automatically reprocess or resend in this stage. |

## Persistence changes expected

The existing `telegram_updates` table has no lifecycle or outcome fields. This stage will require an Alembic migration for processing status, outcome, processing-start/completion timestamps, and reply-delivery status. Exact SQLAlchemy/Pydantic names may follow the current code conventions, but their meanings and state transitions must match this design.

Rows already stored before this stage are marked `completed` with a null processing outcome during the migration so a historical duplicate is acknowledged without replaying it. The migration does not rewrite historical message text; those rows are not sent to the future processor. A historical-data masking operation, if needed, belongs to a separately reviewed data-maintenance step.

Expense rows must remain linked to their source Telegram update. The write path must prevent a re-delivery from creating duplicate expenses while still allowing one update to produce multiple expenses. The exact constraint or stable expense ordinal is an implementation detail to settle against the resulting model.

## Constraints and implementation calls

- Use the current synchronous SQLAlchemy `Session` approach in this stage; do not introduce async database access solely for webhook processing.
- Configure a maximum processing duration. The stale threshold must be greater than that duration plus a recovery margin. Exact numeric values are implementation choices to set alongside concrete client timeouts.
- Never keep a database transaction open while waiting for an LLM or Telegram API response.
- If persisting the reply-delivery status fails after a durable terminal outcome and reply attempt, log a safe diagnostic and return 200. The financial outcome remains durable; automated reply recovery is deferred.
- Logs should use update identifiers and safe error categories, not full message text, secrets, or raw exception payloads.

## Success criteria

- A new supported update durably records its user and masked update, invokes the processor once, persists a terminal result atomically with expenses, attempts its reply, and returns the agreed HTTP status.
- Repeated or concurrent deliveries cannot create duplicate expenses or run two processors for one update.
- A stale processing claim can be reclaimed by one delivery only.
- No graph/model/Telegram call runs inside a database transaction.
- The project’s staged guide can demonstrate the flow without implementing the graph agents in this objective.
