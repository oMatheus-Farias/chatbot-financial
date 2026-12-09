# Financial Tracking

This context records personal expenses sent to the financial chatbot and groups them for later review.

## Language

**User**:
A person who uses the chatbot to record personal expenses.
_Avoid_: Telegram account

**Expense**:
A monetary outflow attributed to a user, with a description, category, currency, and expense date.
_Avoid_: Transaction (too broad for this context)

**Expense candidate**:
Structured data extracted from a user's message that has not yet passed output review and deterministic financial validation, so it is not yet an Expense.
_Avoid_: Expense (before validation)

**Expense date**:
The São Paulo calendar date on which the expense occurred.
_Avoid_: Created date

**Expense category**:
A label used to group related expenses.
_Avoid_: Type
