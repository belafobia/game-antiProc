import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser, DbSession
from app.models import FinanceAccount, Transaction, User
from app.schemas.finance import (
    AccountCreate,
    AccountOut,
    AccountScope,
    AccountUpdate,
    SummaryOut,
    TransactionCreate,
    TransactionOut,
    TransactionUpdate,
)
from app.services.errors import ConflictError, NotFoundError
from app.services.finance import month_range, month_summary
from app.services.patching import apply_patch

router = APIRouter(prefix="/finance", tags=["finance"])

# Mês no formato AAAA-MM (ex.: 2026-12). Fora disso: 422.
Month = Annotated[str, Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")]


# --- Contas -----------------------------------------------------------------


@router.get("/accounts", response_model=list[AccountOut])
def list_accounts(user: CurrentUser, db: DbSession, include_archived: bool = False):
    query = select(FinanceAccount).where(FinanceAccount.user_id == user.id)
    if not include_archived:
        query = query.where(FinanceAccount.active.is_(True))
    return db.scalars(
        query.order_by(FinanceAccount.scope, FinanceAccount.kind, FinanceAccount.name)
    ).all()


@router.post("/accounts", response_model=AccountOut, status_code=status.HTTP_201_CREATED)
def create_account(body: AccountCreate, user: CurrentUser, db: DbSession):
    account = FinanceAccount(user_id=user.id, **body.model_dump())
    db.add(account)
    db.commit()
    db.refresh(account)
    return account


@router.patch("/accounts/{account_id}", response_model=AccountOut)
def update_account(
    account_id: uuid.UUID, body: AccountUpdate, user: CurrentUser, db: DbSession
):
    account = _get_account(db, user, account_id)
    apply_patch(account, body.model_dump(exclude_unset=True), nullable=set())
    db.commit()
    db.refresh(account)
    return account


# --- Transações -------------------------------------------------------------


@router.get("/transactions", response_model=list[TransactionOut])
def list_transactions(
    user: CurrentUser,
    db: DbSession,
    # Mês no formato AAAA-MM. O filtro é obrigatório: sem ele, a lista cresce
    # para sempre (com anos de extrato, seriam milhares de linhas por request).
    month: Month,
    account_id: uuid.UUID | None = None,
):
    start, end = month_range(month)
    query = select(Transaction).where(
        Transaction.user_id == user.id,
        Transaction.date >= start,
        Transaction.date < end,
    )
    if account_id is not None:
        query = query.where(Transaction.account_id == account_id)
    return db.scalars(
        query.order_by(Transaction.date.desc(), Transaction.created_at.desc())
    ).all()


@router.post(
    "/transactions", response_model=TransactionOut, status_code=status.HTTP_201_CREATED
)
def create_transaction(body: TransactionCreate, user: CurrentUser, db: DbSession):
    _get_open_account(db, user, body.account_id)
    transaction = Transaction(user_id=user.id, **body.model_dump())
    db.add(transaction)
    db.commit()
    db.refresh(transaction)
    return transaction


@router.patch("/transactions/{transaction_id}", response_model=TransactionOut)
def update_transaction(
    transaction_id: uuid.UUID, body: TransactionUpdate, user: CurrentUser, db: DbSession
):
    transaction = _get_transaction(db, user, transaction_id)
    changes = body.model_dump(exclude_unset=True)
    # Mudar de conta: a conta nova também precisa ser do usuário e estar ativa.
    if changes.get("account_id") is not None:
        _get_open_account(db, user, changes["account_id"])
    apply_patch(transaction, changes, nullable=set())
    db.commit()
    db.refresh(transaction)
    return transaction


@router.delete("/transactions/{transaction_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_transaction(transaction_id: uuid.UUID, user: CurrentUser, db: DbSession):
    # Apaga de verdade: um lançamento errado não tem histórico a preservar
    # (diferente de tarefas e recompensas, que são arquivadas).
    transaction = _get_transaction(db, user, transaction_id)
    db.delete(transaction)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Dashboard --------------------------------------------------------------


@router.get("/summary", response_model=SummaryOut)
def summary(
    user: CurrentUser, db: DbSession, month: Month, scope: AccountScope | None = None
):
    """Totais do mês (sem transferências). `scope` filtra PF ou PJ; sem ele,
    soma tudo."""
    return month_summary(db, user, month, scope)


# --- Auxiliares -------------------------------------------------------------


def _get_account(db: Session, user: User, account_id: uuid.UUID) -> FinanceAccount:
    # Conta de outro usuário = 404, igual a inexistente: a API não confirma
    # que o id existe.
    account = db.scalar(
        select(FinanceAccount).where(
            FinanceAccount.id == account_id, FinanceAccount.user_id == user.id
        )
    )
    if account is None:
        raise NotFoundError("Conta não encontrada")
    return account


def _get_open_account(db: Session, user: User, account_id: uuid.UUID) -> FinanceAccount:
    # A FK composta já protege o banco; checar aqui troca um 500 por 404/409.
    account = _get_account(db, user, account_id)
    if not account.active:
        raise ConflictError("Conta arquivada")
    return account


def _get_transaction(db: Session, user: User, transaction_id: uuid.UUID) -> Transaction:
    transaction = db.scalar(
        select(Transaction).where(
            Transaction.id == transaction_id, Transaction.user_id == user.id
        )
    )
    if transaction is None:
        raise NotFoundError("Lançamento não encontrado")
    return transaction
