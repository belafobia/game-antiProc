import datetime as dt
import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.finance_account import ACCOUNT_KINDS, ACCOUNT_SCOPES
from app.models.transaction import CATEGORIES

# Literals gerados das mesmas tuplas que viram CHECK no banco: valor inválido
# vira 422 aqui, antes de chegar no banco.
AccountKind = Literal[*ACCOUNT_KINDS]
AccountScope = Literal[*ACCOUNT_SCOPES]
Category = Literal[*CATEGORIES]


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
    balance_cents: int
    previous_expense_cents: int
    by_category: list[CategoryTotal]
    by_account: list[AccountTotal]
