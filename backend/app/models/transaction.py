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
    SmallInteger,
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
    "dividas",
)
INCOME_CATEGORIES = ("salario", "receita_pj", "rendimentos")
# Investimento não é gasto nem renda: é dinheiro guardado. Saída (-) é aporte,
# entrada (+) é resgate. O resumo mostra à parte: entradas - gastos -
# investido = sobra.
INVESTMENT_CATEGORIES = ("investimentos",)
# "outros" serve para os dois lados. Lista fixa: categoria nova = migration
# (o CHECK fica gravado no banco).
CATEGORIES = EXPENSE_CATEGORIES + INCOME_CATEGORIES + INVESTMENT_CATEGORIES + ("outros",)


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
        # Pagamento de conta fixa: só contas fixas do mesmo usuário.
        ForeignKeyConstraint(
            ["bill_id", "user_id"],
            ["finance_bills.id", "finance_bills.user_id"],
            name="fk_finance_transactions_bill_id_user_id_finance_bills",
        ),
        # Cada conta fixa é paga no máximo uma vez por mês. É isto que define
        # "pago": não existe um status separado que possa discordar dos
        # lançamentos. Apagar o lançamento = desmarcar o pagamento.
        UniqueConstraint(
            "bill_id", "bill_month", name="uq_finance_transactions_bill_id_bill_month"
        ),
        CheckConstraint(
            "(bill_id IS NULL) = (bill_month IS NULL)", name="bill_consistent"
        ),
        CheckConstraint(sql_in("category", CATEGORIES), name="category_valid"),
        CheckConstraint(
            "(installment_current IS NULL) = (installment_total IS NULL)"
            " AND (installment_current IS NULL OR"
            " installment_current BETWEEN 1 AND installment_total)",
            name="installment_valid",
        ),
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
    # Preenchidos quando o lançamento é o pagamento de uma conta fixa.
    # bill_month (dia 1 do mês de referência) é separado de `date`: o aluguel
    # de janeiro pago em 30/dez ainda é o aluguel de janeiro.
    # Preenchidos pela importação (manuais ficam null/false).
    import_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("finance_imports.id"), index=True
    )
    # Nome limpo ("IFD*IFOOD CLUB" -> "iFood Club"); description guarda o original.
    merchant: Mapped[str | None] = mapped_column(String(100))
    # Compra parcelada: parcela 3 de 10. Alimenta a projeção dos próximos meses.
    installment_current: Mapped[int | None] = mapped_column(SmallInteger)
    installment_total: Mapped[int | None] = mapped_column(SmallInteger)
    is_subscription: Mapped[bool] = mapped_column(default=False, server_default=false())
    # IOF, juros, multa, anuidade, tarifa: dinheiro que não compra nada.
    is_fee: Mapped[bool] = mapped_column(default=False, server_default=false())
    bill_id: Mapped[uuid.UUID | None]
    bill_month: Mapped[dt.date | None] = mapped_column(Date)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    @property
    def imported(self) -> bool:
        return self.fingerprint is not None
