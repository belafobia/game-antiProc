import datetime as dt
import uuid

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class FinanceSettings(Base):
    """Preferências de finanças do usuário (uma linha por usuário).

    Tabela própria em vez de colunas em `users`: o domínio de finanças fica
    separado do login, e a Fase 4 (consultor) vai acrescentar coisas aqui.
    """

    __tablename__ = "finance_settings"
    __table_args__ = (
        CheckConstraint(
            "monthly_investment_goal_cents IS NULL OR monthly_investment_goal_cents > 0",
            name="goal_positive",
        ),
    )

    # A própria FK é a chave primária: no máximo uma linha por usuário.
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), primary_key=True)
    monthly_investment_goal_cents: Mapped[int | None] = mapped_column(BigInteger)
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
