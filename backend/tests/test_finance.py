import datetime as dt
import uuid

import pytest
from pydantic import ValidationError

from app.models import FinanceBill
from app.schemas.finance import BillCreate, TransactionCreate
from app.services.finance import (
    add_months,
    due_date,
    month_range,
    months_between,
    previous_month,
)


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


# --- Contas fixas ---

def test_add_months_crosses_year_both_ways():
    assert add_months(dt.date(2026, 12, 1), 1) == dt.date(2027, 1, 1)
    assert add_months(dt.date(2027, 1, 1), -1) == dt.date(2026, 12, 1)
    assert add_months(dt.date(2026, 12, 1), 13) == dt.date(2028, 1, 1)


def test_months_between_counts_both_ends():
    # Empréstimo de dez/2026 a mar/2027: dez, jan, fev, mar.
    assert months_between(dt.date(2026, 12, 1), dt.date(2027, 3, 1)) == 4
    # No último mês, falta 1.
    assert months_between(dt.date(2027, 3, 1), dt.date(2027, 3, 1)) == 1


def test_due_day_31_in_february_is_last_day():
    bill = FinanceBill(due_day=31)
    assert due_date(bill, dt.date(2027, 2, 1)) == dt.date(2027, 2, 28)
    assert due_date(bill, dt.date(2028, 2, 1)) == dt.date(2028, 2, 29)  # bissexto
    assert due_date(bill, dt.date(2027, 3, 1)) == dt.date(2027, 3, 31)


def _bill(**overrides):
    data = {
        "account_id": uuid.uuid4(),
        "name": "Aluguel",
        "amount_cents": 138000,
        "category": "moradia",
        "kind": "fixo",
        "due_day": 5,
    }
    return BillCreate(**(data | overrides))


def test_bill_rejects_income_category():
    # Conta fixa é sempre saída: salário não pode ser conta fixa.
    with pytest.raises(ValidationError):
        _bill(category="salario")


def test_bill_rejects_negative_amount_and_bad_month():
    with pytest.raises(ValidationError):
        _bill(amount_cents=-100)
    with pytest.raises(ValidationError):
        _bill(ends_month="2027-13")
    assert _bill(ends_month="2027-12").ends_month == "2027-12"
