"""Regras fixas: o que dá para decidir sem IA, olhando o texto.

Valem para todo mundo (as regras aprendidas, por usuário, ficam no banco).
Ordem importa: a primeira que casar decide.
"""

import re

from app.services.importers.text import normalize
from app.services.importers.types import ParsedRow

# (regex no texto normalizado, sinal exigido ou None, o que aplicar)
_RULES: list[tuple[str, int | None, dict]] = [
    # Pagar a fatura (na conta) / pagamento recebido (no cartão): o dinheiro só
    # muda de lugar. Os gastos são as compras da fatura.
    (r"\bpagamento (de |da )?fatura\b|\bpagamento recebido\b|\bpagamento efetuado\b",
     None, {"category": "outros", "is_transfer": True}),
    # Dinheiro de empréstimo que ENTRA: não é renda nem estorno.
    (r"\b(emprestimo|crediario|financiamento)\b", 1, {"category": "outros", "is_transfer": True}),
    (r"\b(emprestimo|crediario|financiamento)\b", -1, {"category": "dividas"}),
    (r"\biof\b|\bjuros\b|\bmulta\b|\banuidade\b|\btarifa\b|\bencargos?\b",
     None, {"category": "impostos_taxas", "is_fee": True}),
    (r"\brendimentos?\b|\brend pago\b", None, {"category": "rendimentos"}),
    (r"\b(rdb|cdb|lci|lca|vgbl|pgbl|previdencia|tesouro|aplic(acao)? aut|aplicacao|resgate)\b",
     None, {"category": "investimentos"}),
]
_COMPILED = [(re.compile(p), sign, apply) for p, sign, apply in _RULES]


def apply_heuristics(row: ParsedRow) -> bool:
    """Aplica a primeira regra fixa que casar. True se alguma casou."""
    text = normalize(row.description)
    sign = 1 if row.amount_cents > 0 else -1
    for pattern, required_sign, apply in _COMPILED:
        if (required_sign is None or required_sign == sign) and pattern.search(text):
            row.category = apply["category"]
            row.is_transfer = apply.get("is_transfer", False)
            row.is_fee = apply.get("is_fee", row.is_fee)
            row.confidence = 1.0
            row.category_source = "heuristica"
            return True
    return False
