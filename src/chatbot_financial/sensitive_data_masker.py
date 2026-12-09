import re

REDACTED = "[DADO SENSÍVEL REMOVIDO]"

_CPF = re.compile(r"(?<![0-9])(?:[0-9]{3}\.?){2}[0-9]{3}-?[0-9]{2}(?![0-9])")
_CNPJ = re.compile(
    r"(?<![0-9])[0-9]{2}\.?[0-9]{3}\.?[0-9]{3}/?[0-9]{4}-?[0-9]{2}(?![0-9])"
)
_CARD_NUMBER = re.compile(r"(?<![0-9])(?:[0-9][ -]?){13,19}(?![0-9])")
_CVV = re.compile(r"(?i)\b(?:cvv|cvc|código de segurança)\b\s*[:=]?\s*[0-9]{3,4}\b")
_LABELED_BRAZILIAN_PHONE = re.compile(
    r"(?i)\b(?:telefone|celular|fone|whatsapp)\b\s*(?:é|e|:|=)?\s*"
    r"(?:\+?55[\s-]*)?(?:\(?[1-9][0-9]\)?[\s-]*)?"
    r"(?:9[0-9]{4}|[2-5][0-9]{3})[\s-]?[0-9]{4}\b"
)
_PASSWORD = re.compile(r"(?i)(\b(?:senha|password|passcode)\b\s*(?:é|e|:|=)\s*)\S+")
_LABELED_DOCUMENT = re.compile(
    r"(?i)(\b(?:rg|cnh|passaporte|documento)\b\s*"
    r"(?:(?:n(?:úmero|o)?\.?)\s*)?(?:é|e|:|=)\s*)"
    r"[0-9A-Z./-]{5,20}\b"
)


def mask_sensitive_data(text: str) -> str:
    masked = _PASSWORD.sub(rf"\1{REDACTED}", text)
    masked = _CVV.sub(REDACTED, masked)
    masked = _LABELED_BRAZILIAN_PHONE.sub(REDACTED, masked)
    masked = _LABELED_DOCUMENT.sub(rf"\1{REDACTED}", masked)
    masked = _CPF.sub(REDACTED, masked)
    masked = _CNPJ.sub(REDACTED, masked)
    return _CARD_NUMBER.sub(REDACTED, masked)
