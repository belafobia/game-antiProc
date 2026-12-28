"""Leitor de OFX (o formato que o Nubank exporta).

OFX 1.x é SGML: as tags de valor nem sempre fecham (<TRNAMT>-7.60 sem
</TRNAMT>). Por isso um leitor por regex, sem biblioteca: o formato é estável
há 20 anos, e as bibliotecas de OFX para Python estão abandonadas.
"""

import datetime as dt
import re
from decimal import Decimal, InvalidOperation

from app.services.importers.text import find_installment
from app.services.importers.types import ParsedRow, ParsedStatement


class OFXError(ValueError):
    pass


def _tag(name: str, text: str) -> str | None:
    match = re.search(rf"<{name}>([^<\r\n]*)", text)
    return match[1].strip() if match else None


def _date(value: str | None) -> dt.date | None:
    # "20261203000000[-3:BRT]" -> 3/dez/2026. Só o dia importa.
    if not value or len(value) < 8:
        return None
    return dt.date(int(value[:4]), int(value[4:6]), int(value[6:8]))


def _cents(value: str | None) -> int:
    try:
        return int((Decimal(value.replace(",", ".")) * 100).to_integral_value())
    except (AttributeError, InvalidOperation):
        raise OFXError(f"Valor inválido no OFX: {value!r}") from None


def decode(data: bytes) -> str:
    # Nubank manda UTF-8; bancos antigos mandam Latin-1 (CHARSET:1252).
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("latin-1")


def looks_like_ofx(data: bytes) -> bool:
    head = data[:1024].upper()
    return b"OFXHEADER" in head or b"<OFX>" in head


def parse_ofx(data: bytes) -> ParsedStatement:
    text = decode(data)
    if "<STMTTRN>" not in text and "<BANKTRANLIST>" not in text:
        raise OFXError("Arquivo OFX sem lançamentos")

    is_card = "<CCACCTFROM>" in text
    rows = []
    for block in re.findall(r"<STMTTRN>(.*?)</STMTTRN>", text, re.S):
        date = _date(_tag("DTPOSTED", block))
        amount = _cents(_tag("TRNAMT", block))
        description = _tag("MEMO", block) or _tag("NAME", block) or ""
        if date is None or amount == 0:
            continue
        installment = find_installment(description)
        rows.append(
            ParsedRow(
                date=date,
                description=description[:200],
                amount_cents=amount,
                external_id=_tag("FITID", block),
                installment_current=installment[0] if installment else None,
                installment_total=installment[1] if installment else None,
            )
        )

    balance = _tag("BALAMT", text)
    total = None
    if is_card and balance is not None:
        # No cartão, o saldo é o valor da fatura (negativo = a pagar).
        total = -_cents(balance)

    return ParsedStatement(
        source="ofx",
        kind="card" if is_card else "account",
        rows=rows,
        external_account_id=_tag("ACCTID", text),
        period_start=_date(_tag("DTSTART", text)),
        period_end=_date(_tag("DTEND", text)),
        statement_total_cents=total,
        details={"bank": _tag("ORG", text), "balance_cents": _cents(balance) if balance else None},
    )
