import datetime as dt
import uuid

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    String,
    UniqueConstraint,
    false,
    func,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base
from app.models.finance_account import sql_in
from app.models.transaction import EXPENSE_CATEGORIES, INVESTMENT_CATEGORIES

BILL_KINDS = ("fixo", "variavel")
# Conta fixa é sempre saída: gasto, investimento ou "outros". Renda não.
BILL_CATEGORIES = EXPENSE_CATEGORIES + INVESTMENT_CATEGORIES + ("outros",)


class FinanceBill(Base):
    """Conta fixa: algo que se repete todo mês (aluguel, luz, empréstimo).

    A cada mês ela aparece na lista "Contas do mês" para marcar como paga.
    Pagar cria um lançamento ligado a ela (Transaction.bill_id).

    - fixo: valor igual todo mês (aluguel). Marcar como pago usa o previsto.
    - variavel: valor muda (luz). Ao pagar, informa o valor do mês.

    ends_on preenchido = empréstimo ou parcelamento: some da lista depois do
    último mês, e entra na projeção dos próximos meses só até lá.
    """

    __tablename__ = "finance_bills"
    __table_args__ = (
        # Alvo da FK composta em finance_transactions.
        UniqueConstraint("id", "user_id", name="uq_finance_bills_id_user_id"),
        # Só contas (bancárias) do mesmo usuário.
        ForeignKeyConstraint(
            ["account_id", "user_id"],
            ["finance_accounts.id", "finance_accounts.user_id"],
            name="fk_finance_bills_account_id_user_id_finance_accounts",
        ),
        CheckConstraint(sql_in("kind", BILL_KINDS), name="kind_valid"),
        CheckConstraint(sql_in("category", BILL_CATEGORIES), name="category_valid"),
        CheckConstraint("amount_cents > 0", name="amount_positive"),
        CheckConstraint("due_day BETWEEN 1 AND 31", name="due_day_valid"),
        # Meses guardados sempre como dia 1.
        CheckConstraint("EXTRACT(DAY FROM starts_on) = 1", name="starts_on_first_day"),
        CheckConstraint(
            "ends_on IS NULL OR (EXTRACT(DAY FROM ends_on) = 1 AND ends_on >= starts_on)",
            name="ends_on_valid",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    account_id: Mapped[uuid.UUID]
    name: Mapped[str] = mapped_column(String(100))
    # Valor previsto, POSITIVO. O sinal do lançamento sai da categoria na hora
    # de pagar (toda conta fixa é saída de dinheiro).
    amount_cents: Mapped[int] = mapped_column(BigInteger)
    category: Mapped[str] = mapped_column(String(30))
    kind: Mapped[str] = mapped_column(String(10))
    # Dia do vencimento. 31 em fevereiro vira o último dia do mês.
    due_day: Mapped[int]
    # Pagamento de fatura de cartão: o pagamento é transferência (os gastos
    # são as compras da fatura).
    is_transfer: Mapped[bool] = mapped_column(default=False, server_default=false())
    # Primeiro e último mês (dia 1). Sem ends_on: sem fim.
    starts_on: Mapped[dt.date] = mapped_column(Date)
    ends_on: Mapped[dt.date | None] = mapped_column(Date)
    active: Mapped[bool] = mapped_column(default=True, server_default=true())
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    # Na API, meses são "AAAA-MM".
    @property
    def starts_month(self) -> str:
        return f"{self.starts_on.year}-{self.starts_on.month:02d}"

    @property
    def ends_month(self) -> str | None:
        if self.ends_on is None:
            return None
        return f"{self.ends_on.year}-{self.ends_on.month:02d}"
