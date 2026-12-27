import datetime as dt
import uuid

import pytest
from pydantic import ValidationError

from app.services.finance import month_range, previous_month
from app.schemas.finance import TransactionCreate


@pytest.mark.parametrize(
    ("month", "start", "end"),
    [
        ("2026-12", dt.date(2026, 12, 1), dt.date(2027, 1, 1)),  # virada de ano
        ("2028-02", dt.date(2028, 2, 1), dt.date(2028, 3, 1)),  # fevereiro bissexto
        ("2026-04", dt.date(2026, 4, 1), dt.date(2026, 5, 1)),
    ],
)
def test_month_range(month, start, end):
    assert month_range(month) == (start, end)


def test_previous_month_crosses_year():
    assert previous_month("2027-01") == "2026-12"
    assert previous_month("2026-12") == "2026-11"


def _transaction(**overrides):
    data = {
        "account_id": uuid.uuid4(),
        "date": "2026-12-20",
        "description": "Mercado",
        "amount_cents": -1250,
        "category": "mercado",
    }
    return TransactionCreate(**(data | overrides))


def test_transaction_valid():
    t = _transaction()
    assert t.amount_cents == -1250
    assert t.is_transfer is False


def test_transaction_rejects_zero_amount():
    with pytest.raises(ValidationError):
        _transaction(amount_cents=0)


def test_transaction_rejects_unknown_category():
    with pytest.raises(ValidationError):
        _transaction(category="xyz")


def test_transaction_ignores_client_fingerprint():
    # fingerprint é do servidor: o schema descarta se o cliente mandar.
    t = _transaction(fingerprint="forjado", user_id=str(uuid.uuid4()))
    assert "fingerprint" not in t.model_dump()
    assert "user_id" not in t.model_dump()
