import datetime as dt
import uuid

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    false,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base
from app.models.finance_account import sql_in

EXPENSE_CATEGORIES = (
    "moradia",
    "mercado",
    "restaurante_delivery",
    "transporte",
    "saude",
    "educacao",
    "lazer",
    "compras",
    "assinaturas",
    "contas_casa",
    "impostos_taxas",
    "despesa_pj",
)
INCOME_CATEGORIES = ("salario", "pro_labore", "receita_pj", "rendimentos")
# "outros" serve para os dois lados. Lista fixa: categoria nova = migration
# (o CHECK fica gravado no banco).
CATEGORIES = EXPENSE_CATEGORIES + INCOME_CATEGORIES + ("outros",)


class Transaction(Base):
    """Um lançamento de conta, cartão ou dinheiro.

    amount_cents segue a convenção do banco: saída NEGATIVA, entrada
    POSITIVA. Centavos em inteiro, nunca float (0.1 + 0.2 != 0.3). Um estorno
    (+) se anula sozinho com a compra (-) na mesma categoria.

    is_transfer marca dinheiro que só muda de lugar (pagar a fatura,
    PJ -> PF, conta -> conta). O dashboard ignora esses lançamentos; sem isso,
    pagar a fatura contaria os gastos do cartão duas vezes.
    """

    __tablename__ = "finance_transactions"
    __table_args__ = (
        # FK composta: só contas do mesmo usuário.
        ForeignKeyConstraint(
            ["account_id", "user_id"],
            ["finance_accounts.id", "finance_accounts.user_id"],
            name="fk_finance_transactions_account_id_user_id_finance_accounts",
        ),
        # Reimportar o mesmo extrato não duplica nada. Lançamentos manuais têm
        # fingerprint NULL, e no Postgres vários NULL não violam o UNIQUE.
        UniqueConstraint(
            "user_id", "fingerprint", name="uq_finance_transactions_user_id_fingerprint"
        ),
        CheckConstraint(sql_in("category", CATEGORIES), name="category_valid"),
        CheckConstraint("amount_cents <> 0", name="amount_nonzero"),
        # Consulta principal: lançamentos do usuário num intervalo de datas.
        Index("ix_finance_transactions_user_id_date", "user_id", "date"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    account_id: Mapped[uuid.UUID]
    # Date, não DateTime: o extrato só diz o dia. Hora inventada vira bug de
    # fuso (compra de 23h aparecendo no dia seguinte).
    date: Mapped[dt.date] = mapped_column(Date)
    description: Mapped[str] = mapped_column(String(200))
    # BigInteger: Integer estoura em ~R$ 21 milhões. Improvável, mas de graça.
    amount_cents: Mapped[int] = mapped_column(BigInteger)
    category: Mapped[str] = mapped_column(String(30))
    is_transfer: Mapped[bool] = mapped_column(default=False, server_default=false())
    # Hash de conta + data + valor + descrição, preenchido na importação
    # (Fase 3). Nunca vem do cliente.
    fingerprint: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    @property
    def imported(self) -> bool:
        return self.fingerprint is not None
