import datetime as dt
from dataclasses import dataclass, field
from typing import Literal


@dataclass
class ParsedRow:
    date: dt.date
    # Texto original do banco.
    description: str
    # Saída negativa, entrada positiva (convenção do sistema).
    amount_cents: int
    # ID do lançamento dado pelo banco (FITID do OFX). Ajuda a deduplicar.
    external_id: str | None = None
    merchant: str | None = None
    category: str | None = None
    # 0 a 1. Regras e heurísticas valem 1.
    confidence: float = 0.0
    # Quem decidiu a categoria: "regra", "heuristica", "gemini" ou None.
    category_source: str | None = None
    installment_current: int | None = None
    installment_total: int | None = None
    is_subscription: bool = False
    is_fee: bool = False
    is_transfer: bool = False


@dataclass
class DailyBalance:
    date: dt.date
    balance_cents: int


@dataclass
class ParsedStatement:
    source: Literal["ofx", "pdf"]
    kind: Literal["card", "account"]
    rows: list[ParsedRow]
    # Como o banco identifica a conta (ACCTID, final do cartão).
    external_account_id: str | None = None
    period_start: dt.date | None = None
    period_end: dt.date | None = None
    # Fatura: total a pagar, positivo.
    statement_total_cents: int | None = None
    # Extrato em PDF: saldos para conferir se nenhuma linha foi pulada.
    opening_balance_cents: int | None = None
    daily_balances: list[DailyBalance] = field(default_factory=list)
    # Vencimento, juros, parcelas futuras... (vai para FinanceImport.details).
    details: dict = field(default_factory=dict)
