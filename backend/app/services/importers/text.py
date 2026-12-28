import hashlib
import re
import unicodedata

# Palavras genéricas de extrato: não identificam com quem foi a transação.
# Ficam fora dos padrões das regras ("pix enviado fulana" -> "fulana").
_NOISE = re.compile(
    r"\b(transferencia|enviada|enviado|recebida|recebido|pelo|pix|pagamento|pagto|"
    r"compra|debito|credito|cartao|qr|code|de|da|do|das|dos|para|em|no|na|ltda|"
    r"me|eireli|sa|s a)\b"
)


def normalize(text: str) -> str:
    """Minúsculas, sem acento, sem números nem pontuação, espaços simples.

    "Transferência enviada pelo Pix - FULANA SOUZA - •••.123.456-••"
    -> "transferencia enviada pelo pix fulana souza"
    Números saem porque mudam a cada lançamento (CPF mascarado, ID, data).
    """
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = re.sub(r"[^a-z ]+", " ", text.lower())
    return re.sub(r"\s+", " ", text).strip()


def rule_pattern(text: str) -> str:
    """Padrão de regra a partir do nome: normalizado e sem palavras genéricas.

    Sem as genéricas, a regra "fulana souza lima" não pega todo Pix.
    """
    pattern = re.sub(r"\s+", " ", _NOISE.sub(" ", normalize(text))).strip()
    return pattern[:100]


def fingerprint(
    account_id: str,
    date: str,
    amount_cents: int,
    description: str,
    external_id: str | None,
    occurrence: int,
) -> str:
    """Identidade de um lançamento importado, para não importar duas vezes.

    occurrence: a n-ésima linha idêntica no mesmo arquivo. Duas corridas de
    R$ 7,60 no mesmo dia são DUAS corridas; sem isso, a segunda sumiria.
    Reimportar o mesmo arquivo gera os mesmos números, então a duplicata é
    pega. external_id (FITID) sozinho não basta: no Nubank o IOF de uma compra
    internacional vem com o MESMO FITID da compra.
    """
    key = "|".join(
        [account_id, date, str(amount_cents), normalize(description), external_id or "", str(occurrence)]
    )
    return hashlib.sha256(key.encode()).hexdigest()


def occurrences(keys: list[tuple]) -> list[int]:
    """Para cada chave, quantas vezes ela já apareceu antes na lista."""
    seen: dict[tuple, int] = {}
    result = []
    for key in keys:
        result.append(seen.get(key, 0))
        seen[key] = seen.get(key, 0) + 1
    return result


_INSTALLMENT = re.compile(r"(?:parcela\s*)?\b(\d{1,2})\s*/\s*(\d{1,2})\b", re.IGNORECASE)


def find_installment(description: str) -> tuple[int, int] | None:
    """'Youcom Fl - Parcela 2/2' -> (2, 2). Ignora coisas como datas (25/12)."""
    for match in _INSTALLMENT.finditer(description):
        current, total = int(match[1]), int(match[2])
        if 1 <= current <= total <= 48 and total > 1:
            return current, total
    return None
