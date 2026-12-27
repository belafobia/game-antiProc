"""Regras da aba de finanças: mês, lado (gasto x renda) e resumo do mês.

Convenção de amount_cents: saída negativa, entrada positiva. O que é gasto
ou renda vem da CATEGORIA, não do sinal: um estorno (+) em "compras" diminui
o gasto com compras, não vira renda. Só "outros" usa o sinal para decidir.
"""

import datetime as dt

from sqlalchemy import BigInteger, ColumnElement, and_, case, cast, func, or_, select
from sqlalchemy.orm import Session

from app.models import FinanceAccount, Transaction, User
from app.models.transaction import EXPENSE_CATEGORIES, INCOME_CATEGORIES


def month_range(month: str) -> tuple[dt.date, dt.date]:
    """'2026-12' -> (1/dez/2026, 1/jan/2027). Fim exclusivo: `date < end`
    funciona para qualquer mês, sem calcular se ele tem 28, 30 ou 31 dias."""
    year, mon = map(int, month.split("-"))
    start = dt.date(year, mon, 1)
    end = dt.date(year + 1, 1, 1) if mon == 12 else dt.date(year, mon + 1, 1)
    return start, end


def previous_month(month: str) -> str:
    year, mon = map(int, month.split("-"))
    return f"{year - 1}-12" if mon == 1 else f"{year}-{mon - 1:02d}"


# Lado do lançamento, calculado no banco.
_is_expense = or_(
    Transaction.category.in_(EXPENSE_CATEGORIES),
    and_(Transaction.category == "outros", Transaction.amount_cents < 0),
)
_is_income = or_(
    Transaction.category.in_(INCOME_CATEGORIES),
    and_(Transaction.category == "outros", Transaction.amount_cents > 0),
)
# Gasto e renda em valor positivo, que é como a tela mostra. coalesce: SUM de
# zero linhas é NULL, e NULL no Python vira None, não 0. cast: no Postgres,
# SUM de inteiro volta como numeric (Decimal no Python).
_expense_sum = cast(
    func.coalesce(func.sum(case((_is_expense, -Transaction.amount_cents), else_=0)), 0),
    BigInteger,
)
_income_sum = cast(
    func.coalesce(func.sum(case((_is_income, Transaction.amount_cents), else_=0)), 0),
    BigInteger,
)


def _filters(
    user: User, month: str, scope: str | None
) -> list[ColumnElement[bool]]:
    start, end = month_range(month)
    conditions = [
        Transaction.user_id == user.id,
        Transaction.date >= start,
        Transaction.date < end,
        # Transferência só muda o dinheiro de lugar: contar seria contar duas
        # vezes (ex.: os gastos do cartão + o pagamento da fatura).
        Transaction.is_transfer.is_(False),
    ]
    if scope is not None:
        conditions.append(FinanceAccount.scope == scope)
    return conditions


def _base(*columns):
    return select(*columns).join(
        FinanceAccount, FinanceAccount.id == Transaction.account_id
    )


def _expense_by_category(
    db: Session, user: User, month: str, scope: str | None
) -> dict[str, int]:
    rows = db.execute(
        _base(Transaction.category, _expense_sum)
        .where(*_filters(user, month, scope), _is_expense)
        .group_by(Transaction.category)
    ).all()
    return {category: total for category, total in rows}


def month_summary(db: Session, user: User, month: str, scope: str | None) -> dict:
    """Resumo do mês, agregado no banco (SUM ... GROUP BY).

    Agregar no banco, e não no front, faz a resposta ter o mesmo tamanho
    com 10 ou 10 mil lançamentos no mês.
    """
    income, expense = db.execute(
        _base(_income_sum, _expense_sum).where(*_filters(user, month, scope))
    ).one()

    current = _expense_by_category(db, user, month, scope)
    previous = _expense_by_category(db, user, previous_month(month), scope)
    by_category = [
        {
            "category": category,
            "expense_cents": current.get(category, 0),
            "previous_cents": previous.get(category, 0),
        }
        for category in current.keys() | previous.keys()
        # Compra + estorno no mesmo mês zera a categoria: não é gasto.
        if current.get(category) or previous.get(category)
    ]
    by_category.sort(key=lambda c: (-c["expense_cents"], -c["previous_cents"]))

    account_rows = db.execute(
        _base(Transaction.account_id, _expense_sum, _income_sum)
        .where(*_filters(user, month, scope))
        .group_by(Transaction.account_id)
    ).all()
    by_account = [
        {"account_id": account_id, "expense_cents": exp, "income_cents": inc}
        for account_id, exp, inc in account_rows
    ]
    by_account.sort(key=lambda a: -a["expense_cents"])

    return {
        "month": month,
        "scope": scope,
        "income_cents": income,
        "expense_cents": expense,
        "balance_cents": income - expense,
        "previous_expense_cents": sum(previous.values()),
        "by_category": by_category,
        "by_account": by_account,
    }
