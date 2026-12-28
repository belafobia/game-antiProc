import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    String,
    UniqueConstraint,
    func,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

ACCOUNT_KINDS = ("checking", "credit_card", "cash")
# PF e PJ separados: gasto da empresa não pode poluir o dashboard pessoal.
ACCOUNT_SCOPES = ("pf", "pj")


def sql_in(column: str, values: tuple[str, ...]) -> str:
    """Monta "coluna IN ('a', 'b')" a partir da tupla do código.

    Assim o CHECK do banco e o Literal do schema nascem da mesma lista. Os
    valores são constantes do código, nunca entrada do usuário: concatenar
    aqui não abre espaço para SQL injection.
    """
    quoted = ", ".join(f"'{v}'" for v in values)
    return f"{column} IN ({quoted})"


class FinanceAccount(Base):
    """Conta corrente, cartão de crédito ou dinheiro vivo.

    Dinheiro vivo é só uma conta do tipo 'cash' com lançamentos manuais: o
    resto do sistema não precisa saber a diferença.
    """

    __tablename__ = "finance_accounts"
    __table_args__ = (
        # Alvo da FK composta em finance_transactions: garante no banco que
        # uma transação só entra em conta do mesmo usuário.
        UniqueConstraint("id", "user_id", name="uq_finance_accounts_id_user_id"),
        # Uma conta do banco = uma conta aqui (por usuário).
        UniqueConstraint(
            "user_id", "external_id", name="uq_finance_accounts_user_id_external_id"
        ),
        CheckConstraint(sql_in("kind", ACCOUNT_KINDS), name="kind_valid"),
        CheckConstraint(sql_in("scope", ACCOUNT_SCOPES), name="scope_valid"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    kind: Mapped[str] = mapped_column(String(20))
    scope: Mapped[str] = mapped_column(String(2))
    # Como o banco identifica a conta nos arquivos (ACCTID do OFX, final do
    # cartão no PDF). Gravado no primeiro upload: nos seguintes, o sistema
    # reconhece sozinho de qual conta é o arquivo.
    external_id: Mapped[str | None] = mapped_column(String(64))
    active: Mapped[bool] = mapped_column(default=True, server_default=true())
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
