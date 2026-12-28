"""Gemini: lê PDFs (Itaú) e categoriza lançamentos que nenhuma regra conhece.

Duas chamadas diferentes, com saída em JSON validado por schema (Pydantic):
- extract_pdf: documento -> lista de lançamentos + totais/saldos para conferir;
- categorize: lista de descrições (do OFX) -> categoria, nome limpo, marcas.

O Gemini só recebe o que precisa: na categorização vão a descrição e o
valor, não o arquivo. Chave no tier PAGO: no gratuito, o Google pode usar o
conteúdo enviado.
"""

import datetime as dt
from typing import Literal

from pydantic import BaseModel, Field

from app.core.config import settings
from app.models.transaction import CATEGORIES
from app.services.errors import DomainError
from app.services.importers.types import DailyBalance, ParsedRow, ParsedStatement

Category = Literal[*CATEGORIES]

CONTEXT = """Contexto da pessoa: trabalha como PJ (pejotizada). Recebe o salário de clientes na conta PJ
e transfere para as contas PF. Pix ou transferência de cliente/empresa contratante = receita_pj.
DAS e contador = impostos_taxas. Transferência entre contas da própria pessoa (o nome dela ou da empresa
dela dos dois lados) = is_transfer. Pagamento de fatura de cartão = is_transfer.
Dinheiro de empréstimo/crediário que ENTRA = is_transfer; parcela paga de empréstimo = dividas.
Aplicação/resgate (CDB, RDB, VGBL, aplicação automática) = investimentos; rendimento = rendimentos.
Pix para pessoa física sem outra pista = outros, com confiança baixa."""


class GeminiUnavailable(DomainError):
    status_code = 503


class GeminiFailed(DomainError):
    status_code = 502


def _client():
    if not settings.gemini_api_key:
        raise GeminiUnavailable("Leitura de PDF indisponível: falta configurar a GEMINI_API_KEY")
    from google import genai  # import tardio: o app sobe mesmo sem a biblioteca carregada

    # 3 min: um extrato de 5 páginas levou ~1 min no teste.
    return genai.Client(api_key=settings.gemini_api_key, http_options={"timeout": 180_000})


def _generate(contents: list, schema: type[BaseModel]) -> BaseModel:
    from google.genai import types

    # O cliente precisa viver até a resposta chegar: criado como temporário
    # (_client().models...), o Python o descarta no meio e fecha a conexão.
    client = _client()
    try:
        response = client.models.generate_content(
            model=settings.gemini_model,
            contents=contents,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=schema,
                # 0: o mesmo documento deve dar sempre o mesmo resultado.
                temperature=0,
            ),
        )
    except DomainError:
        raise
    except Exception as exc:  # rede, cota, chave inválida: vira erro legível
        raise GeminiFailed(f"O Gemini não conseguiu ler o arquivo ({type(exc).__name__})") from exc
    if response.parsed is None:
        raise GeminiFailed("O Gemini devolveu uma resposta fora do formato")
    return response.parsed


# --- PDF ------------------------------------------------------------------------


class _Tx(BaseModel):
    date: str = Field(description="AAAA-MM-DD. Se o PDF mostrar só dia/mês, deduza o ano pelo período do documento.")
    description_raw: str = Field(description="Texto do lançamento como aparece no PDF (junte as linhas quebradas)")
    merchant: str = Field(description="Nome limpo do estabelecimento ou da pessoa (sem 'PIX ENVIADO', 'COMPRA DÉBITO' etc.)")
    amount_cents: int = Field(description="Centavos. SAÍDA (compra, tarifa, juros, Pix enviado) NEGATIVA; entrada, estorno, pagamento recebido POSITIVA")
    installment_current: int | None = Field(description="Parcela atual se for compra parcelada (3 em '03/10'), senão null")
    installment_total: int | None
    category: Category
    confidence: float = Field(description="0 a 1: certeza da categoria")
    is_subscription: bool = Field(description="Serviço recorrente mensal (streaming, apps, academia)")
    is_fee: bool = Field(description="IOF, juros, multa, anuidade, tarifa, encargos")
    is_transfer: bool


class _Balance(BaseModel):
    date: str = Field(description="AAAA-MM-DD")
    balance_cents: int = Field(description="Saldo do dia em centavos, COM SINAL (negativo se a conta estava no vermelho)")


class _Statement(BaseModel):
    kind: Literal["fatura_cartao", "extrato_conta"]
    account_id: str | None = Field(description="Cartão: os 4 últimos dígitos. Conta: agência/conta como impresso.")
    period_start: str | None = Field(description="AAAA-MM-DD")
    period_end: str | None = Field(description="AAAA-MM-DD")
    due_date: str | None = Field(description="Fatura: vencimento AAAA-MM-DD")
    total_cents: int | None = Field(description="Fatura: total a pagar, positivo. Extrato: null")
    previous_balance_cents: int | None = Field(description="Fatura: valor da fatura anterior, se informado")
    interest_cents: int | None = Field(description="Fatura: juros/encargos de rotativo cobrados nesta fatura, se houver")
    next_invoices_installments_cents: int | None = Field(description="Fatura: total de parcelas já lançadas para as próximas faturas, se informado")
    opening_balance_cents: int | None = Field(description="Extrato: saldo ANTERIOR ao primeiro lançamento do período, COM SINAL")
    daily_balances: list[_Balance] = Field(description="Extrato: TODOS os saldos do dia impressos (linhas de data + saldo sem descrição). Fatura: vazio")
    transactions: list[_Tx] = Field(description="TODOS os lançamentos, sem pular nenhum, incluindo cartões adicionais. NÃO inclua linhas de saldo nem parcelas de faturas futuras.")


_PDF_PROMPT = f"""Você extrai dados de faturas de cartão e extratos bancários brasileiros.
Leia o documento inteiro e devolva TODOS os lançamentos do período, sem resumir e sem pular linhas.
Valores em centavos inteiros; saída negativa, entrada positiva; datas AAAA-MM-DD.
Atenção ao sinal dos SALDOS: conta no vermelho tem saldo negativo.
{CONTEXT}"""


def _d(value: str | None) -> dt.date | None:
    try:
        return dt.date.fromisoformat(value) if value else None
    except ValueError:
        return None


def extract_pdf(data: bytes) -> ParsedStatement:
    from google.genai import types

    st: _Statement = _generate(
        [types.Part.from_bytes(data=data, mime_type="application/pdf"), _PDF_PROMPT], _Statement
    )
    rows = []
    for t in st.transactions:
        date = _d(t.date)
        if date is None or t.amount_cents == 0:
            continue
        has_installment = t.installment_current and t.installment_total
        rows.append(
            ParsedRow(
                date=date,
                description=t.description_raw[:200],
                amount_cents=t.amount_cents,
                merchant=t.merchant[:100] or None,
                category=t.category,
                confidence=t.confidence,
                category_source="gemini",
                installment_current=t.installment_current if has_installment else None,
                installment_total=t.installment_total if has_installment else None,
                is_subscription=t.is_subscription,
                is_fee=t.is_fee,
                is_transfer=t.is_transfer,
            )
        )
    is_card = st.kind == "fatura_cartao"
    return ParsedStatement(
        source="pdf",
        kind="card" if is_card else "account",
        rows=rows,
        external_account_id=st.account_id,
        period_start=_d(st.period_start),
        period_end=_d(st.period_end),
        statement_total_cents=st.total_cents if is_card else None,
        opening_balance_cents=None if is_card else st.opening_balance_cents,
        daily_balances=[
            DailyBalance(d, b.balance_cents) for b in st.daily_balances if (d := _d(b.date))
        ],
        details={
            "due_date": st.due_date,
            "previous_balance_cents": st.previous_balance_cents,
            "interest_cents": st.interest_cents,
            "next_invoices_installments_cents": st.next_invoices_installments_cents,
        },
    )


# --- Categorização (OFX) --------------------------------------------------------


class _Item(BaseModel):
    i: int = Field(description="O mesmo índice recebido")
    merchant: str = Field(description="Nome limpo do estabelecimento ou da pessoa")
    category: Category
    confidence: float
    is_subscription: bool
    is_fee: bool
    is_transfer: bool


class _Items(BaseModel):
    items: list[_Item]


def categorize(rows: list[ParsedRow], account_label: str) -> None:
    """Preenche categoria/nome limpo/marcas dos lançamentos, no lugar.

    Manda só descrição, valor e data (não o arquivo). Em lotes de 150 para
    a resposta não ficar longa demais.
    """
    for start in range(0, len(rows), 150):
        batch = rows[start : start + 150]
        lines = "\n".join(
            f"{i}\t{r.date.isoformat()}\t{r.amount_cents}\t{r.description}" for i, r in enumerate(batch)
        )
        prompt = (
            f"Categorize cada lançamento da conta '{account_label}'. Formato: índice, data, valor em "
            f"centavos (saída negativa), descrição. Devolva um item por índice.\n{CONTEXT}\n\n{lines}"
        )
        result: _Items = _generate([prompt], _Items)
        for item in result.items:
            if 0 <= item.i < len(batch):
                row = batch[item.i]
                row.merchant = item.merchant[:100] or None
                row.category = item.category
                row.confidence = item.confidence
                row.category_source = "gemini"
                row.is_subscription = item.is_subscription
                row.is_fee = item.is_fee
                row.is_transfer = item.is_transfer
