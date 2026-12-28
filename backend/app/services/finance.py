"""Regras da aba de finanças: mês, lado do lançamento, resumo, contas fixas
e projeção.

Convenção de amount_cents: saída negativa, entrada positiva. O lado
(gasto, renda ou investimento) vem da CATEGORIA, não do sinal: um estorno (+)
em "compras" diminui o gasto com compras, não vira renda. Só "outros" usa o
sinal para decidir.
"""

import calendar
import datetime as dt
import uuid

from sqlalchemy import BigInteger, ColumnElement, and_, case, cast, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import FinanceAccount, FinanceBill, FinanceSettings, Transaction, User
from app.models.transaction import (
    EXPENSE_CATEGORIES,
    INCOME_CATEGORIES,
    INVESTMENT_CATEGORIES,
)
from app.services.errors import ConflictError, InvalidInputError, NotFoundError
from app.services.importers.text import normalize
from app.services.periods import today

# --- Meses -------------------------------------------------------------------
# Na API, mês é "AAAA-MM". No banco, é a data do dia 1.


def month_start(month: str) -> dt.date:
    year, mon = map(int, month.split("-"))
    return dt.date(year, mon, 1)


def month_str(day: dt.date) -> str:
    return f"{day.year}-{day.month:02d}"


def add_months(day: dt.date, months: int) -> dt.date:
    """Dia 1 do mês `months` meses depois (ou antes, se negativo)."""
    index = day.year * 12 + day.month - 1 + months
    return dt.date(index // 12, index % 12 + 1, 1)


def month_range(month: str) -> tuple[dt.date, dt.date]:
    """'2026-12' -> (1/dez/2026, 1/jan/2027). Fim exclusivo: `date < end`
    funciona para qualquer mês, sem calcular se ele tem 28, 30 ou 31 dias."""
    start = month_start(month)
    return start, add_months(start, 1)


def previous_month(month: str) -> str:
    return month_str(add_months(month_start(month), -1))


def months_between(start: dt.date, end: dt.date) -> int:
    """Quantos meses de `start` até `end`, contando os dois (jan..mar = 3)."""
    return (end.year - start.year) * 12 + end.month - start.month + 1


# --- Lado do lançamento (calculado no banco) ------------------------------------

_is_expense = or_(
    Transaction.category.in_(EXPENSE_CATEGORIES),
    and_(Transaction.category == "outros", Transaction.amount_cents < 0),
)
_is_income = or_(
    Transaction.category.in_(INCOME_CATEGORIES),
    and_(Transaction.category == "outros", Transaction.amount_cents > 0),
)
_is_investment = Transaction.category.in_(INVESTMENT_CATEGORIES)


def _positive_sum(condition, sign: int):
    """SUM do valor, só das linhas que passam em `condition`, em positivo.

    coalesce: SUM de zero linhas é NULL (None no Python), não 0.
    cast: no Postgres, SUM de inteiro volta como numeric (Decimal no Python).
    """
    return cast(
        func.coalesce(
            func.sum(case((condition, sign * Transaction.amount_cents), else_=0)), 0
        ),
        BigInteger,
    )


# Gasto e aporte são saídas (-): o sinal é invertido para mostrar positivo.
# Um resgate (+) de investimento desconta do investido no mês.
_expense_sum = _positive_sum(_is_expense, -1)
_income_sum = _positive_sum(_is_income, 1)
_invested_sum = _positive_sum(_is_investment, -1)


def _filters(user: User, month: str, scope: str | None) -> list[ColumnElement[bool]]:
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


# --- Preferências ---------------------------------------------------------------


def get_settings(db: Session, user: User) -> FinanceSettings:
    """Preferências do usuário. Sem linha no banco = valores padrão (a linha
    só é criada quando ele salva algo)."""
    return db.get(FinanceSettings, user.id) or FinanceSettings(user_id=user.id)


def save_settings(db: Session, user: User, changes: dict) -> FinanceSettings:
    settings = db.get(FinanceSettings, user.id)
    if settings is None:
        settings = FinanceSettings(user_id=user.id)
        db.add(settings)
    for field, value in changes.items():
        setattr(settings, field, value)
    db.commit()
    db.refresh(settings)
    return settings


# --- Resumo do mês --------------------------------------------------------------


def month_summary(db: Session, user: User, month: str, scope: str | None) -> dict:
    """Resumo do mês, agregado no banco (SUM ... GROUP BY).

    Agregar no banco, e não no front, faz a resposta ter o mesmo tamanho
    com 10 ou 10 mil lançamentos no mês.

    sobra = entradas - gastos - investido. Investimento fica fora dos gastos:
    é dinheiro guardado, não perdido.
    """
    income, expense, invested = db.execute(
        _base(_income_sum, _expense_sum, _invested_sum).where(
            *_filters(user, month, scope)
        )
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
        "invested_cents": invested,
        "balance_cents": income - expense - invested,
        "previous_expense_cents": sum(previous.values()),
        "investment_goal_cents": get_settings(db, user).monthly_investment_goal_cents,
        "by_category": by_category,
        "by_account": by_account,
    }


# --- Contas fixas ---------------------------------------------------------------


def due_date(bill: FinanceBill, month: dt.date) -> dt.date:
    """Vencimento da conta no mês. Dia 31 em fevereiro vira o último dia."""
    last_day = calendar.monthrange(month.year, month.month)[1]
    return month.replace(day=min(bill.due_day, last_day))


def _runs_in(month: dt.date):
    """Condição: a conta está ativa e dentro do período no mês."""
    return and_(
        FinanceBill.active.is_(True),
        FinanceBill.starts_on <= month,
        or_(FinanceBill.ends_on.is_(None), FinanceBill.ends_on >= month),
    )


def month_bills(db: Session, user: User, month: str) -> list[dict]:
    """Contas fixas do mês, com o pagamento (se houver).

    Entra quem está em vigor no mês OU já foi paga nele: arquivar uma conta
    hoje não apaga o histórico de que ela foi paga em meses anteriores.
    """
    start = month_start(month)
    payments = {
        t.bill_id: t
        for t in db.scalars(
            select(Transaction).where(
                Transaction.user_id == user.id, Transaction.bill_month == start
            )
        )
    }
    bills = db.scalars(
        select(FinanceBill).where(
            FinanceBill.user_id == user.id,
            or_(_runs_in(start), FinanceBill.id.in_(list(payments))),
        )
    ).all()

    result = []
    for bill in bills:
        payment = payments.get(bill.id)
        result.append(
            {
                "bill": bill,
                "due_date": due_date(bill, start),
                # Inclui o mês atual: no último mês, "1".
                "remaining_months": months_between(start, bill.ends_on)
                if bill.ends_on
                else None,
                "payment": {
                    "transaction_id": payment.id,
                    "amount_cents": -payment.amount_cents,
                    "date": payment.date,
                }
                if payment
                else None,
            }
        )
    result.sort(key=lambda b: (b["due_date"], b["bill"].name))
    return result


def get_bill(db: Session, user: User, bill_id: uuid.UUID) -> FinanceBill:
    bill = db.scalar(
        select(FinanceBill).where(FinanceBill.id == bill_id, FinanceBill.user_id == user.id)
    )
    if bill is None:
        raise NotFoundError("Conta fixa não encontrada")
    return bill


def pay_bill(
    db: Session,
    user: User,
    bill_id: uuid.UUID,
    month: str,
    amount_cents: int | None,
    date: dt.date | None,
) -> Transaction:
    """Marca a conta como paga no mês: cria o lançamento ligado a ela.

    Sem valor: usa o previsto (contas fixas). Sem data: hoje, se o mês é o
    atual; senão, o vencimento (marcar meses passados depois do fato).
    """
    bill = get_bill(db, user, bill_id)
    start = month_start(month)
    if start < bill.starts_on or (bill.ends_on and start > bill.ends_on):
        raise InvalidInputError("Esta conta não vale para esse mês")

    account = db.get(FinanceAccount, bill.account_id)
    if account is None or not account.active:
        raise ConflictError("A conta de pagamento está arquivada")

    if date is None:
        now = today()
        date = now if month_str(now) == month else due_date(bill, start)

    transaction = Transaction(
        user_id=user.id,
        account_id=bill.account_id,
        date=date,
        description=bill.name,
        # Conta fixa é sempre saída: valor positivo vira negativo.
        amount_cents=-(amount_cents or bill.amount_cents),
        category=bill.category,
        is_transfer=bill.is_transfer,
        bill_id=bill.id,
        bill_month=start,
    )
    db.add(transaction)
    try:
        db.commit()
    except IntegrityError:
        # UNIQUE (bill_id, bill_month): dois cliques rápidos, ou outra aba.
        db.rollback()
        raise ConflictError("Esta conta já foi paga nesse mês") from None
    db.refresh(transaction)
    return transaction


# --- Projeção -------------------------------------------------------------------


def future_installments(db: Session, user: User, start: dt.date, months: int) -> dict[dt.date, int]:
    """Quanto as compras parceladas já comprometem em cada mês futuro.

    A mesma compra aparece em várias faturas (1/3, 2/3...): agrupa por
    conta + descrição sem o "x/y" + valor + total, e usa a parcela mais
    recente. Cada parcela restante cai um mês depois da anterior.
    """
    rows = db.scalars(
        select(Transaction).where(
            Transaction.user_id == user.id,
            Transaction.installment_total.is_not(None),
            Transaction.installment_current < Transaction.installment_total,
            Transaction.is_transfer.is_(False),
            Transaction.amount_cents < 0,
        )
    ).all()
    latest: dict[tuple, Transaction] = {}
    for t in rows:
        key = (t.account_id, normalize(t.merchant or t.description), t.amount_cents, t.installment_total)
        if key not in latest or t.installment_current > latest[key].installment_current:
            latest[key] = t

    end = add_months(start, months - 1)
    result: dict[dt.date, int] = {}
    for t in latest.values():
        base = t.date.replace(day=1)
        for k in range(1, t.installment_total - t.installment_current + 1):
            month = add_months(base, k)
            if start <= month <= end:
                result[month] = result.get(month, 0) - t.amount_cents
    return result



def projection(db: Session, user: User, start_month: str, months: int) -> list[dict]:
    """Quanto as contas fixas e as parcelas do cartão comprometem nos
    próximos meses.

    Usa o valor PREVISTO das contas em vigor (conta variável entra pelo
    previsto). Pagamento de fatura fica de fora: é transferência, os gastos
    reais estão nas compras.

    Calculado no Python: são poucas contas fixas (dezenas), e a regra de
    período fica mais legível que em SQL.
    """
    start = month_start(start_month)
    end = add_months(start, months - 1)
    bills = db.scalars(
        select(FinanceBill).where(
            FinanceBill.user_id == user.id,
            FinanceBill.active.is_(True),
            FinanceBill.is_transfer.is_(False),
            FinanceBill.starts_on <= end,
            or_(FinanceBill.ends_on.is_(None), FinanceBill.ends_on >= start),
        )
    ).all()

    installments = future_installments(db, user, start, months)
    result = []
    for i in range(months):
        month = add_months(start, i)
        running = [
            b
            for b in bills
            if b.starts_on <= month and (b.ends_on is None or b.ends_on >= month)
        ]
        debt = sum(b.amount_cents for b in running if b.category == "dividas")
        invest = sum(
            b.amount_cents for b in running if b.category in INVESTMENT_CATEGORIES
        )
        total = sum(b.amount_cents for b in running)
        result.append(
            {
                "month": month_str(month),
                "debt_cents": debt,
                "investment_cents": invest,
                "other_cents": total - debt - invest,
                # Parcelas de compras no cartão (vindas das faturas importadas).
                "installments_cents": installments.get(month, 0),
                # Empréstimos/parcelas pagos pela última vez neste mês.
                "ending": sorted(b.name for b in running if b.ends_on == month),
            }
        )
    return result
