"""Testes da importação. Dados INVENTADOS: nunca usar extratos reais aqui
(o repositório é público no GitHub)."""

import datetime as dt

from app.services.importers.heuristics import apply_heuristics
from app.services.importers.ofx import looks_like_ofx, parse_ofx
from app.services.importers.text import (
    find_installment,
    fingerprint,
    normalize,
    occurrences,
    rule_pattern,
)
from app.services.importers.types import DailyBalance, ParsedRow, ParsedStatement
from app.services.imports import reconcile

CARD_OFX = b"""OFXHEADER:100
DATA:OFXSGML
VERSION:102

<OFX><CREDITCARDMSGSRSV1><CCSTMTTRNRS><CCSTMTRS>
<CURDEF>BRL
<CCACCTFROM><ACCTID>abc-123</CCACCTFROM>
<BANKTRANLIST><DTSTART>20261103000000[-3:BRT]<DTEND>20261203000000[-3:BRT]
<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20261124000000[-3:BRT]<TRNAMT>-114.40<FITID>f1<MEMO>Loja X* Assinatura</STMTTRN>
<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20261124000000[-3:BRT]<TRNAMT>-4.00<FITID>f1<MEMO>IOF de "Loja X* Assinatura"</STMTTRN>
<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20261201000000[-3:BRT]<TRNAMT>-50.00<FITID>f2<MEMO>Roupas Fl - Parcela 2/3</STMTTRN>
<STMTTRN><TRNTYPE>CREDIT<DTPOSTED>20261110000000[-3:BRT]<TRNAMT>300.00<FITID>f3<MEMO>Pagamento recebido</STMTTRN>
</BANKTRANLIST>
<LEDGERBAL><BALAMT>-168.40<DTASOF>20261203</LEDGERBAL>
</CCSTMTRS></CCSTMTTRNRS></CREDITCARDMSGSRSV1></OFX>
"""


def test_parse_card_ofx():
    assert looks_like_ofx(CARD_OFX)
    st = parse_ofx(CARD_OFX)
    assert st.kind == "card"
    assert st.external_account_id == "abc-123"
    assert st.period_start == dt.date(2026, 11, 3)
    assert st.statement_total_cents == 16840  # saldo -168,40 = fatura a pagar
    assert [r.amount_cents for r in st.rows] == [-11440, -400, -5000, 30000]
    parcel = st.rows[2]
    assert (parcel.installment_current, parcel.installment_total) == (2, 3)


def test_card_reconciles_after_heuristics():
    st = parse_ofx(CARD_OFX)
    for row in st.rows:
        apply_heuristics(row)
    # "Pagamento recebido" vira transferência e sai da soma; IOF vira tarifa.
    assert st.rows[3].is_transfer
    assert st.rows[1].is_fee and st.rows[1].category == "impostos_taxas"
    [check] = reconcile(st)
    assert check["ok"] is True


def test_card_reconcile_flags_missing_row():
    st = parse_ofx(CARD_OFX)
    for row in st.rows:
        apply_heuristics(row)
    st.rows.pop(0)  # simula o Gemini pulando uma linha
    [check] = reconcile(st)
    assert check["ok"] is False
    assert "114,40" in check["message"]


def _row(day, cents, desc="x"):
    return ParsedRow(date=dt.date(2026, 12, day), description=desc, amount_cents=cents)


def test_account_daily_balances_weekend_goes_to_next_balance():
    st = ParsedStatement(
        source="pdf",
        kind="account",
        opening_balance_cents=-10000,  # conta no vermelho
        rows=[_row(4, 50000), _row(6, -2000), _row(8, -1000)],  # dia 6 é sábado
        daily_balances=[DailyBalance(dt.date(2026, 12, 4), 40000), DailyBalance(dt.date(2026, 12, 8), 37000)],
    )
    [check] = reconcile(st)
    assert check["ok"] is True


def test_account_daily_balances_point_wrong_day():
    st = ParsedStatement(
        source="pdf",
        kind="account",
        opening_balance_cents=-10000,
        rows=[_row(4, -50000), _row(8, -1000)],  # sinal errado no dia 4
        daily_balances=[DailyBalance(dt.date(2026, 12, 4), 40000), DailyBalance(dt.date(2026, 12, 8), 39000)],
    )
    [check] = reconcile(st)
    # No dia 4 o erro ainda se explica como "saldos sem o sinal" (o saldo
    # inicial não tinha confirmação); no dia 8, com o saldo já confirmado,
    # não se explica mais: a conferência pega.
    assert check["ok"] is False and "08/12" in check["message"]


def test_normalize_and_rule_pattern():
    memo = "Transferência enviada pelo Pix - FULANA DE TAL SOUZA - •••.123.456-•• - BCO"
    assert normalize(memo).startswith("transferencia enviada pelo pix fulana de tal souza")
    assert rule_pattern("PIX ENVIADO Fulana de Tal Souza") == "fulana tal souza"
    assert f" {rule_pattern('Fulana de Tal Souza')} " in f" {rule_pattern(memo)} "


def test_fingerprint_same_ride_twice_is_two_rows():
    keys = [("d", -760, "99app"), ("d", -760, "99app"), ("d", -1350, "99app")]
    assert occurrences(keys) == [0, 1, 0]
    a = fingerprint("acc", "2026-12-01", -760, "99app *99app", None, 0)
    b = fingerprint("acc", "2026-12-01", -760, "99app *99app", None, 1)
    assert a != b
    # Mesmo arquivo de novo: mesmo fingerprint (duplicata detectada).
    assert a == fingerprint("acc", "2026-12-01", -760, "99app *99app", None, 0)


def test_find_installment_ignores_dates():
    assert find_installment("Youcom - Parcela 2/2") == (2, 2)
    assert find_installment("LOJA 03/10") == (3, 10)
    assert find_installment("Compra em 25/12") is None
    assert find_installment("Item 1/1") is None


def test_heuristics_loan_inflow_is_transfer_and_payment_is_debt():
    entrada = _row(1, 100000, "ENTRADA CREDIARIO BANCO 12345")
    parcela = _row(2, -56094, "Pagamento de parcela de empréstimo")
    apply_heuristics(entrada)
    apply_heuristics(parcela)
    assert entrada.is_transfer and entrada.category == "outros"
    assert parcela.category == "dividas" and not parcela.is_transfer


def test_account_balance_with_lost_minus_sign_is_accepted():
    # Conta no vermelho: o PDF mostra "536,58" onde o saldo é -536,58.
    st = ParsedStatement(
        source="pdf",
        kind="account",
        opening_balance_cents=42536,  # também sem o "-"
        rows=[_row(1, -11122), _row(2, 100000)],
        daily_balances=[DailyBalance(dt.date(2026, 12, 1), 53658), DailyBalance(dt.date(2026, 12, 2), 46342)],
    )
    [check] = reconcile(st)
    assert check["ok"] is True
    assert "sem o sinal" in check["message"]


def test_unknown_format_is_rejected_before_any_llm_call():
    import pytest

    from app.services.errors import InvalidInputError
    from app.services.imports import _parse

    with pytest.raises(InvalidInputError):
        _parse(b"isto nao e um extrato")
