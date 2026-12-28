import datetime as dt
import uuid

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base
from app.models.finance_account import sql_in
from app.models.transaction import CATEGORIES


class FinanceRule(Base):
    """Regra aprendida: descrição que contém `pattern` -> categoria (e,
    opcionalmente, pagamento de uma conta fixa).

    Ex.: "fulana souza lima" -> moradia, conta fixa Aluguel.

    Aplicada ANTES do Gemini: de graça, instantânea e sempre igual. O Gemini
    só categoriza o que nenhuma regra conhece.
    """

    __tablename__ = "finance_rules"
    __table_args__ = (
        UniqueConstraint("user_id", "pattern", name="uq_finance_rules_user_id_pattern"),
        ForeignKeyConstraint(
            ["bill_id", "user_id"],
            ["finance_bills.id", "finance_bills.user_id"],
            name="fk_finance_rules_bill_id_user_id_finance_bills",
        ),
        CheckConstraint(sql_in("category", CATEGORIES), name="category_valid"),
        CheckConstraint("length(pattern) >= 3", name="pattern_min_length"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    # Texto normalizado (minúsculas, sem acento, sem números/pontuação).
    pattern: Mapped[str] = mapped_column(String(100))
    category: Mapped[str] = mapped_column(String(30))
    is_transfer: Mapped[bool] = mapped_column(default=False)
    bill_id: Mapped[uuid.UUID | None]
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
