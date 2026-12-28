import datetime as dt
import uuid
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.finance_account import ACCOUNT_KINDS, ACCOUNT_SCOPES
from app.models.finance_bill import BILL_CATEGORIES, BILL_KINDS
from app.models.transaction import CATEGORIES

# Literals gerados das mesmas tuplas que viram CHECK no banco: valor inválido
# vira 422 aqui, antes de chegar no banco.
AccountKind = Literal[*ACCOUNT_KINDS]
AccountScope = Literal[*ACCOUNT_SCOPES]
Category = Literal[*CATEGORIES]
BillCategory = Literal[*BILL_CATEGORIES]
BillKind = Literal[*BILL_KINDS]
# Mês "AAAA-MM".
MonthStr = Annotated[str, Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")]


class AccountCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    kind: AccountKind
    scope: AccountScope


class AccountUpdate(BaseModel):
    """PATCH. `kind` não muda: um cartão não vira conta corrente.
    `active=false` arquiva (o histórico de transações continua)."""

    name: str | None = Field(default=None, min_length=1, max_length=100)
    scope: AccountScope | None = None
    active: bool | None = None


class AccountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    kind: AccountKind
    scope: AccountScope
    active: bool
    created_at: dt.datetime


def _nonzero(value: int | None) -> int | None:
    # Lançamento de R$ 0 não é gasto nem entrada: 422 aqui em vez de estourar
    # o CHECK do banco (500).
    if value == 0:
        raise ValueError("O valor não pode ser zero")
    return value


# Sem user_id e sem fingerprint: user_id vem do token, e fingerprint é
# calculado pelo servidor na importação. Aceitar do cliente permitiria lançar
# na conta de outra pessoa ou "bloquear" uma importação futura com um hash
# forjado.
class TransactionCreate(BaseModel):
    account_id: uuid.UUID
    date: dt.date
    description: str = Field(min_length=1, max_length=200)
    # Saída negativa, entrada positiva. Ex.: gasto de R$ 12,50 = -1250.
    amount_cents: int = Field(description="Saída negativa, entrada positiva")
    category: Category
    is_transfer: bool = False

    _check_amount = field_validator("amount_cents")(_nonzero)


class TransactionUpdate(BaseModel):
    account_id: uuid.UUID | None = None
    date: dt.date | None = None
    description: str | None = Field(default=None, min_length=1, max_length=200)
    amount_cents: int | None = None
    category: Category | None = None
    is_transfer: bool | None = None

    _check_amount = field_validator("amount_cents")(_nonzero)


class TransactionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    account_id: uuid.UUID
    date: dt.date
    description: str
    amount_cents: int
    category: Category
    is_transfer: bool
    # Pagamento de conta fixa (null nos demais).
    bill_id: uuid.UUID | None
    # Só para mostrar ("importado" x "manual"); o valor em si não interessa
    # ao front.
    imported: bool
    created_at: dt.datetime


class CategoryTotal(BaseModel):
    category: Category
    # Gasto em valor positivo (estornos já descontados).
    expense_cents: int
    previous_cents: int


class AccountTotal(BaseModel):
    account_id: uuid.UUID
    expense_cents: int
    income_cents: int


class SummaryOut(BaseModel):
    """Resumo do mês. Valores em centavos e POSITIVOS (gasto de R$ 10 = 1000):
    aqui o sinal já foi resolvido pela categoria."""

    month: str
    scope: AccountScope | None
    income_cents: int
    expense_cents: int
    invested_cents: int
    # Sobra = entradas - gastos - investido.
    balance_cents: int
    previous_expense_cents: int
    investment_goal_cents: int | None
    by_category: list[CategoryTotal]
    by_account: list[AccountTotal]


# --- Contas fixas ---


class BillCreate(BaseModel):
    account_id: uuid.UUID
    name: str = Field(min_length=1, max_length=100)
    # Previsto, POSITIVO (R$ 1.380,00 = 138000).
    amount_cents: int = Field(gt=0)
    category: BillCategory
    kind: BillKind
    due_day: int = Field(ge=1, le=31)
    is_transfer: bool = False
    # Sem starts_month: a partir do mês atual.
    starts_month: MonthStr | None = None
    # Último mês (empréstimo, parcelamento). Sem: não termina.
    ends_month: MonthStr | None = None


class BillUpdate(BaseModel):
    """PATCH. `ends_month: null` tira o fim. `active=false` arquiva."""

    account_id: uuid.UUID | None = None
    name: str | None = Field(default=None, min_length=1, max_length=100)
    amount_cents: int | None = Field(default=None, gt=0)
    category: BillCategory | None = None
    kind: BillKind | None = None
    due_day: int | None = Field(default=None, ge=1, le=31)
    is_transfer: bool | None = None
    starts_month: MonthStr | None = None
    ends_month: MonthStr | None = None
    active: bool | None = None


class BillOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    account_id: uuid.UUID
    name: str
    amount_cents: int
    category: BillCategory
    kind: BillKind
    due_day: int
    is_transfer: bool
    starts_month: str
    ends_month: str | None
    active: bool


class BillPaymentOut(BaseModel):
    transaction_id: uuid.UUID
    # Valor pago, positivo.
    amount_cents: int
    date: dt.date


class MonthBillOut(BaseModel):
    bill: BillOut
    due_date: dt.date
    # Meses que faltam contando este (no último mês: 1). Null: sem fim.
    remaining_months: int | None
    payment: BillPaymentOut | None


class BillPay(BaseModel):
    month: MonthStr
    # Sem valor: o previsto. Conta variável manda o valor do mês.
    amount_cents: int | None = Field(default=None, gt=0)
    date: dt.date | None = None


# --- Preferências e projeção ---


class SettingsOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    monthly_investment_goal_cents: int | None


class SettingsUpdate(BaseModel):
    # null tira a meta.
    monthly_investment_goal_cents: int | None = Field(default=None, gt=0)


class ProjectionMonthOut(BaseModel):
    month: str
    debt_cents: int
    investment_cents: int
    other_cents: int
    ending: list[str]
