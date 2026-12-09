import pytest

from chatbot_financial.sensitive_data_masker import REDACTED, mask_sensitive_data


@pytest.mark.parametrize(
    "phone_number",
    [
        "(11) 98765-4321",
        "+55 (11) 98765-4321",
        "11 3456-7890",
    ],
)
def test_masks_brazilian_phone_number_when_labeled(phone_number: str) -> None:
    masked = mask_sensitive_data(f"Meu telefone é {phone_number}")

    assert REDACTED in masked
    assert phone_number not in masked
