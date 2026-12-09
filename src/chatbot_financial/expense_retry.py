from enum import StrEnum


class ExpenseRetryReason(StrEnum):
    INVALID_OUTPUT_SCHEMA = "invalid_output_schema"
    INVALID_AMOUNT = "invalid_amount"
    INVALID_CURRENCY_CODE = "invalid_currency_code"
    UNSUPPORTED_DATA = "unsupported_data"
    SENSITIVE_DATA = "sensitive_data"
    UNSAFE_INSTRUCTION = "unsafe_instruction"
