import uuid
from typing import Annotated

from fastapi import APIRouter, File, Form, Query, Response, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser, DbSession
from app.models import FinanceAccount, FinanceBill, FinanceRule, Transaction, User
from app.schemas.finance import (
    AccountCreate,
    AccountOut,
    AccountScope,
    AccountUpdate,
    BillCreate,
    BillOut,
    BillPay,
    BillUpdate,
    ImportCommitIn,
    ImportCommitOut,
    ImportPreviewOut,
    MonthBillOut,
    RuleOut,
    ProjectionMonthOut,
    SettingsOut,
    SettingsUpdate,
    SummaryOut,
    TransactionCreate,
    TransactionOut,
    TransactionUpdate,
)
from app.services.errors import ConflictError, InvalidInputError, NotFoundError
from app.services.finance import (
    get_bill,
    get_settings,
    month_bills,
    month_range,
    month_start,
    month_str,
    month_summary,
    pay_bill,
    projection,
    save_settings,
)
from app.services import imports
from app.services.periods import today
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


@router.get("/projection", response_model=list[ProjectionMonthOut])
def get_projection(
    user: CurrentUser,
    db: DbSession,
    month: Month | None = None,
    months: Annotated[int, Query(ge=1, le=36)] = 12,
):
    """Quanto as contas fixas comprometem por mês, a partir de `month`
    (padrão: o mês atual)."""
    return projection(db, user, month or month_str(today()), months)


# --- Contas fixas -----------------------------------------------------------


@router.get("/bills", response_model=list[MonthBillOut])
def list_month_bills(user: CurrentUser, db: DbSession, month: Month):
    """Contas fixas do mês, ordenadas pelo vencimento, com o pagamento."""
    return month_bills(db, user, month)


@router.post("/bills", response_model=BillOut, status_code=status.HTTP_201_CREATED)
def create_bill(body: BillCreate, user: CurrentUser, db: DbSession):
    _get_open_account(db, user, body.account_id)
    data = body.model_dump(exclude={"starts_month", "ends_month"})
    bill = FinanceBill(
        user_id=user.id,
        **data,
        starts_on=month_start(body.starts_month or month_str(today())),
        ends_on=month_start(body.ends_month) if body.ends_month else None,
    )
    _check_period(bill)
    db.add(bill)
    db.commit()
    db.refresh(bill)
    return bill


@router.patch("/bills/{bill_id}", response_model=BillOut)
def update_bill(bill_id: uuid.UUID, body: BillUpdate, user: CurrentUser, db: DbSession):
    bill = get_bill(db, user, bill_id)
    changes = body.model_dump(exclude_unset=True)
    if changes.get("account_id") is not None:
        _get_open_account(db, user, changes["account_id"])
    # Meses chegam como "AAAA-MM" e são guardados como dia 1.
    if "starts_month" in changes:
        value = changes.pop("starts_month")
        changes["starts_on"] = month_start(value) if value else None
    if "ends_month" in changes:
        value = changes.pop("ends_month")
        changes["ends_on"] = month_start(value) if value else None
    # Mudanças valem para os próximos pagamentos; os já feitos (lançamentos)
    # ficam como foram.
    apply_patch(bill, changes, nullable={"ends_on"})
    _check_period(bill)
    db.commit()
    db.refresh(bill)
    return bill


@router.post(
    "/bills/{bill_id}/payments",
    response_model=TransactionOut,
    status_code=status.HTTP_201_CREATED,
)
def pay(bill_id: uuid.UUID, body: BillPay, user: CurrentUser, db: DbSession):
    """Marca como paga no mês (cria o lançamento). Para desmarcar, apague o
    lançamento: DELETE /finance/transactions/{id}."""
    return pay_bill(db, user, bill_id, body.month, body.amount_cents, body.date)


# --- Importação -------------------------------------------------------------


@router.post("/imports/preview", response_model=ImportPreviewOut)
def preview_import(
    user: CurrentUser,
    db: DbSession,
    file: Annotated[UploadFile, File(description="OFX ou PDF do extrato/fatura")],
    account_id: Annotated[uuid.UUID | None, Form()] = None,
):
    """Lê o arquivo e devolve o que encontrou, SEM salvar. Sem account_id, tenta
    reconhecer a conta pelo arquivo. PDF passa pelo Gemini (pode levar ~1 min)."""
    data = file.file.read(imports.MAX_FILE_BYTES + 1)
    return imports.preview(db, user, file.filename or "arquivo", data, account_id)


@router.post("/imports", response_model=ImportCommitOut, status_code=status.HTTP_201_CREATED)
def commit_import(body: ImportCommitIn, user: CurrentUser, db: DbSession):
    """Salva as linhas revisadas e aprende as regras marcadas."""
    return imports.commit(db, user, body)


@router.get("/rules", response_model=list[RuleOut])
def list_rules(user: CurrentUser, db: DbSession):
    return db.scalars(
        select(FinanceRule).where(FinanceRule.user_id == user.id).order_by(FinanceRule.pattern)
    ).all()


@router.delete("/rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_rule(rule_id: uuid.UUID, user: CurrentUser, db: DbSession):
    rule = db.scalar(
        select(FinanceRule).where(FinanceRule.id == rule_id, FinanceRule.user_id == user.id)
    )
    if rule is None:
        raise NotFoundError("Regra não encontrada")
    db.delete(rule)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Preferências -----------------------------------------------------------


@router.get("/settings", response_model=SettingsOut)
def read_settings(user: CurrentUser, db: DbSession):
    return get_settings(db, user)


@router.patch("/settings", response_model=SettingsOut)
def update_settings(body: SettingsUpdate, user: CurrentUser, db: DbSession):
    return save_settings(db, user, body.model_dump(exclude_unset=True))


# --- Auxiliares -------------------------------------------------------------


def _check_period(bill: FinanceBill) -> None:
    # 422 aqui em vez de estourar o CHECK do banco (500).
    if bill.ends_on is not None and bill.ends_on < bill.starts_on:
        raise InvalidInputError("O último mês não pode ser antes do primeiro")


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
