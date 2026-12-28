import datetime as dt
import uuid

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base
from app.models.finance_account import sql_in

IMPORT_SOURCES = ("ofx", "pdf")


class FinanceImport(Base):
    """Um arquivo importado (extrato ou fatura). O arquivo em si NÃO é
    guardado: é lido, vira lançamentos e é descartado (tem CPF, endereço e
    todas as compras; e o disco do Render é apagado a cada deploy).
    """

    __tablename__ = "finance_imports"
    __table_args__ = (
        # O mesmo arquivo duas vezes: recusado antes de ler (e de pagar o Gemini).
        UniqueConstraint(
            "user_id", "file_sha256", name="uq_finance_imports_user_id_file_sha256"
        ),
        ForeignKeyConstraint(
            ["account_id", "user_id"],
            ["finance_accounts.id", "finance_accounts.user_id"],
            name="fk_finance_imports_account_id_user_id_finance_accounts",
        ),
        CheckConstraint(sql_in("source", IMPORT_SOURCES), name="source_valid"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    account_id: Mapped[uuid.UUID]
    source: Mapped[str] = mapped_column(String(10))
    filename: Mapped[str] = mapped_column(String(255))
    # Impressão digital do arquivo (SHA-256 em hex), não o conteúdo.
    file_sha256: Mapped[str] = mapped_column(String(64))
    period_start: Mapped[dt.date | None] = mapped_column(Date)
    period_end: Mapped[dt.date | None] = mapped_column(Date)
    # Fatura: total a pagar (positivo). Extrato: null.
    statement_total_cents: Mapped[int | None] = mapped_column(BigInteger)
    rows_count: Mapped[int] = mapped_column(Integer)
    # Dados extras do documento (vencimento, juros, parcelas futuras...). JSONB
    # porque variam por banco e só são lidos inteiros (pelo consultor, Fase 4).
    details: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
