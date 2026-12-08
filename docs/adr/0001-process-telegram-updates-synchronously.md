# ADR 0001: Process Telegram Updates Synchronously

- Status: Accepted
- Date: 2026-12-07

## Context

The financial chatbot receives Telegram text updates through a FastAPI webhook. The project uses Controller → Use Case → Repository and PostgreSQL. Expense extraction will later use LangGraph and model agents. The project is educational, and the owner chose to keep this stage direct, without a queue or worker.

Synchronous model and Telegram calls keep the HTTP request open and can take longer than database work. Telegram may redeliver a webhook after a non-2xx response, and an update may produce multiple expenses. The system therefore needs durable lifecycle state and idempotent side effects.

## Decision

The webhook will process a supported update synchronously: persist the user and masked update, atomically claim it, invoke the application-level expense processor, commit the terminal outcome with expenses, attempt a Telegram reply, then return HTTP 200.

Return HTTP 5xx when the initial update cannot be durably saved, when the terminal expense/outcome transaction fails, or when the same update is actively processing and cannot yet be claimed. Return 200 for completed duplicates and after a durable terminal result plus a reply attempt, including when reply delivery fails.

Store processing status, terminal outcome, processing timestamps, and reply-delivery status separately. Reclaim a processing claim only after its configured stale threshold and through an atomic condition. Do not hold database transactions open across model or Telegram API calls.

Implementing the actual graph and its agents is a separate stage. A queue, worker, FastAPI background task, public replay endpoint, and manual replay command are not part of this decision. Manual recovery after Telegram exhausts retries is deferred.

## Consequences

### Positive

- The end-to-end request path remains visible in one use case and fits the current learning scope.
- Durable status and idempotent writes prevent ordinary webhook retries from duplicating expenses.
- Database failures that leave work incomplete can trigger Telegram redelivery; stale-claim logic prevents concurrent processing.

### Trade-offs

- Webhook latency includes graph and Telegram API time.
- Telegram documents only a reasonable number of retries, so this design does not guarantee automatic recovery after retries are exhausted.
- A future manual replay mechanism or durable worker may be needed as operational requirements grow.
- Processing and external reply delivery cannot be made one atomic transaction; reply delivery status is recorded separately.

## Alternatives considered

- **Queue and worker:** better isolates webhook acknowledgment from long processing and supports durable retries, but adds infrastructure outside the current project scope.
- **FastAPI `BackgroundTasks`:** simpler than a queue, but work is not durable across process termination and would weaken recovery semantics.
