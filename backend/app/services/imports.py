"""Importação de extratos e faturas: pré-visualizar e confirmar.

Pré-visualizar NÃO grava nada: lê o arquivo, aplica regras, marca
duplicatas, sugere contas fixas e confere os totais. A pessoa revisa na tela
e manda de volta só o que quer salvar. Sem tabela de rascunho: com 3
usuárias, o "rascunho" pode morar no navegador. Com milhares, a leitura
(que leva até 1 min) iria para uma fila, e o resultado para uma tabela.

Ordem de quem decide a categoria: regra aprendida (da pessoa) > regra fixa
(heurística) > Gemini.
"""

import datetime as dt
import hashlib
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import FinanceAccount, FinanceBill, FinanceImport, FinanceRule, Transaction, User
from app.services.errors import ConflictError, InvalidInputError, NotFoundError
from app.services.importers import gemini
from app.services.importers.heuristics import apply_heuristics
from app.services.importers.ofx import OFXError, looks_like_ofx, parse_ofx
from app.services.importers.text import fingerprint, normalize, occurrences, rule_pattern
from app.services.importers.types import ParsedRow, ParsedStatement

MAX_FILE_BYTES = 10 * 1024 * 1024


def _first_day(day: dt.date) -> dt.date:
    return day.replace(day=1)


def _brl(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    reais, cents = divmod(abs(cents), 100)
    return f"{sign}R$ {reais:,}".replace(",", ".") + f",{cents:02d}"


# --- Leitura ----------------------------------------------------------------------


def _release(db: Session) -> None:
    """Devolve a conexão ao pool antes de esperar o Gemini (até ~1 min).

    Segurar uma conexão parada por tanto tempo é desperdício (com mais
    usuárias, esgotaria o pool) e o Neon derruba conexão ociosa no meio de
    uma transação. Só leituras até aqui: nada a perder. A próxima consulta
    pega outra conexão (pool_pre_ping testa se ela está viva).
    """
    db.close()


def _parse(data: bytes) -> ParsedStatement:
    if looks_like_ofx(data):
        try:
            return parse_ofx(data)
        except OFXError as exc:
            raise InvalidInputError(str(exc)) from None
    if data[:5] == b"%PDF-":
        return gemini.extract_pdf(data)
    raise InvalidInputError("Formato não reconhecido: envie um OFX ou um PDF")


def _find_account(
    db: Session, user: User, account_id: uuid.UUID | None, external_id: str | None
) -> FinanceAccount | None:
    if account_id is not None:
        account = db.scalar(
            select(FinanceAccount).where(
                FinanceAccount.id == account_id, FinanceAccount.user_id == user.id
            )
        )
        if account is None:
            raise NotFoundError("Conta não encontrada")
        return account
    if external_id:
        return db.scalar(
            select(FinanceAccount).where(
                FinanceAccount.user_id == user.id,
                FinanceAccount.external_id == external_id,
                FinanceAccount.active.is_(True),
            )
        )
    return None


# --- Categorias -------------------------------------------------------------------


def _load_rules(db: Session, user: User) -> list[FinanceRule]:
    rules = db.scalars(select(FinanceRule).where(FinanceRule.user_id == user.id)).all()
    # Mais longa primeiro: "fulana souza lima" ganha de "fulana".
    return sorted(rules, key=lambda r: -len(r.pattern))


def _apply_rule(row: ParsedRow, rules: list[FinanceRule]) -> FinanceRule | None:
    haystack = f" {normalize(row.description)} {normalize(row.merchant or '')} "
    for rule in rules:
        if f" {rule.pattern} " in haystack:
            row.category = rule.category
            row.is_transfer = rule.is_transfer
            row.confidence = 1.0
            row.category_source = "regra"
            return rule
    return None


def _categorize(
    statement: ParsedStatement, rules: list[FinanceRule], account_label: str
) -> dict[int, FinanceRule]:
    """Decide a categoria de cada linha. Devolve as regras que casaram (por
    índice), porque uma regra pode apontar para uma conta fixa."""
    matched: dict[int, FinanceRule] = {}
    pending: list[ParsedRow] = []
    for i, row in enumerate(statement.rows):
        if rule := _apply_rule(row, rules):
            matched[i] = rule
        elif not apply_heuristics(row) and row.category is None:
            pending.append(row)

    # OFX não traz categoria: o Gemini categoriza o que sobrou (só o texto).
    if pending:
        try:
            gemini.categorize(pending, account_label)
        except gemini.GeminiUnavailable:
            pass
        for row in pending:
            if row.category is None:
                row.category = "outros"
    return matched


# --- Conferência ------------------------------------------------------------------


def reconcile(statement: ParsedStatement) -> list[dict]:
    """Confere se nenhuma linha foi pulada ou lida errado.

    - Fatura: soma das compras (sem o pagamento da anterior) = total impresso.
    - Extrato em PDF: saldo anterior + lançamentos do dia = saldo impresso,
      dia a dia. Aponta o dia exato que não fecha.
    - OFX de conta: vem do sistema do banco, não de leitura; nada a conferir.
    """
    checks = []
    rows = statement.rows
    if statement.kind == "card" and statement.statement_total_cents is not None:
        computed = -sum(r.amount_cents for r in rows if not r.is_transfer)
        total = statement.statement_total_cents
        if computed == total:
            checks.append({"ok": True, "message": f"Soma dos lançamentos ({_brl(computed)}) = total da fatura"})
        else:
            checks.append({
                "ok": False,
                "message": f"Soma dos lançamentos ({_brl(computed)}) não bate com o total da fatura "
                f"({_brl(total)}): diferença de {_brl(total - computed)}. Confira se falta algum lançamento.",
            })
    elif statement.kind == "account" and statement.daily_balances:
        balances = sorted(statement.daily_balances, key=lambda b: b.date)
        prev_balance = statement.opening_balance_cents
        prev_date = None
        bad = []
        sign_fixed = 0
        # Saldo "confirmado" = fechou com lançamentos. Só um saldo NÃO
        # confirmado (o inicial, ou um sem movimento antes) pode ter o sinal
        # trocado: senão um lançamento com sinal errado passaria escondido.
        prev_confirmed = False
        for b in balances:
            balance = b.balance_cents
            if prev_balance is not None:
                # (dia anterior com saldo, este dia]: compra de sábado entra no
                # saldo da segunda.
                moved = sum(
                    r.amount_cents for r in rows
                    if r.date <= b.date and (prev_date is None or r.date > prev_date)
                )
                # O Itaú desenha o "-" do saldo negativo de um jeito que a
                # leitura perde (visto em dez/2026). Os LANÇAMENTOS são a
                # fonte confiável: se só o sinal de um saldo diverge, aceita e
                # segue com o saldo corrigido.
                starts = [prev_balance] if prev_confirmed else [prev_balance, -prev_balance]
                for start_balance in starts:
                    expected = start_balance + moved
                    if expected in (balance, -balance):
                        sign_fixed += (expected != balance) + (start_balance != prev_balance)
                        balance = expected
                        prev_confirmed = prev_confirmed or moved != 0
                        break
                else:
                    bad.append(b.date)
            prev_balance, prev_date = balance, b.date
        if bad:
            days = ", ".join(d.strftime("%d/%m") for d in bad[:5])
            checks.append({
                "ok": False,
                "message": f"Os saldos não fecham em {len(bad)} dia(s) ({days}). "
                "Confira os lançamentos desses dias.",
            })
        else:
            note = f"; {sign_fixed} saldo(s) negativo(s) vieram sem o sinal no PDF" if sign_fixed else ""
            checks.append({"ok": True, "message": f"Saldos conferidos dia a dia ({len(balances)} dias){note}"})
    elif statement.source == "ofx":
        checks.append({"ok": True, "message": "OFX vem direto do sistema do banco: valores exatos"})
    else:
        checks.append({"ok": None, "message": "Sem total ou saldos para conferir: revise com atenção"})
    return checks


# --- Contas fixas -----------------------------------------------------------------


def _bill_runs(bill: FinanceBill, month: dt.date) -> bool:
    return bill.active and bill.starts_on <= month and (bill.ends_on is None or bill.ends_on >= month)


class _BillMatcher:
    """Sugere qual conta fixa um lançamento está pagando.

    Por regra ("Pix para a Fulana" -> Aluguel) ou por valor exato na mesma conta.
    Cada conta fixa é paga no máximo uma vez por mês.
    """

    def __init__(self, db: Session, user: User):
        self.bills = {
            b.id: b for b in db.scalars(select(FinanceBill).where(FinanceBill.user_id == user.id))
        }
        self.paid = set(
            db.execute(
                select(Transaction.bill_id, Transaction.bill_month).where(
                    Transaction.user_id == user.id, Transaction.bill_id.is_not(None)
                )
            ).all()
        )

    def match(self, row: ParsedRow, account_id: uuid.UUID | None, rule: FinanceRule | None):
        """(bill, ja_paga) ou (None, False)."""
        if row.amount_cents >= 0:
            return None, False
        month = _first_day(row.date)
        candidates = []
        if rule and rule.bill_id in self.bills:
            candidates.append(self.bills[rule.bill_id])
        candidates += [
            b for b in self.bills.values()
            if b.account_id == account_id and b.amount_cents == -row.amount_cents
        ]
        for bill in candidates:
            if _bill_runs(bill, month):
                already = (bill.id, month) in self.paid
                if not already:
                    self.paid.add((bill.id, month))  # o próximo do mês não pega a mesma
                return bill, already
        return None, False


# --- Pré-visualizar ---------------------------------------------------------------


def preview(
    db: Session, user: User, filename: str, data: bytes, account_id: uuid.UUID | None
) -> dict:
    if len(data) > MAX_FILE_BYTES:
        raise InvalidInputError("Arquivo grande demais (máximo 10 MB)")
    sha = hashlib.sha256(data).hexdigest()
    previous = db.scalar(
        select(FinanceImport).where(FinanceImport.user_id == user.id, FinanceImport.file_sha256 == sha)
    )
    if previous is not None:
        # Antes de ler: não paga o Gemini de novo à toa.
        raise ConflictError(
            f"Este arquivo já foi importado em {previous.created_at:%d/%m/%Y}"
        )

    _release(db)
    statement = _parse(data)
    account = _find_account(db, user, account_id, statement.external_account_id)
    label = f"{account.name} ({account.scope.upper()})" if account else "conta não identificada"
    rules = _load_rules(db, user)
    _release(db)
    rule_by_row = _categorize(statement, rules, label)

    checks = reconcile(statement)
    if account and (account.kind == "credit_card") != (statement.kind == "card"):
        checks.append({
            "ok": False,
            "message": f"O arquivo parece {'uma fatura de cartão' if statement.kind == 'card' else 'um extrato de conta'}, "
            f"mas a conta escolhida é {account.name}.",
        })

    keys = [(r.date, r.amount_cents, normalize(r.description), r.external_id) for r in statement.rows]
    occ = occurrences(keys)
    fps = [
        fingerprint(str(account.id), r.date.isoformat(), r.amount_cents, r.description, r.external_id, o)
        if account else None
        for r, o in zip(statement.rows, occ)
    ]
    existing = set()
    manual: list[Transaction] = []
    if account and statement.rows:
        existing = set(
            db.scalars(
                select(Transaction.fingerprint).where(
                    Transaction.user_id == user.id, Transaction.fingerprint.in_([f for f in fps if f])
                )
            )
        )
        dates = [r.date for r in statement.rows]
        manual = list(
            db.scalars(
                select(Transaction).where(
                    Transaction.user_id == user.id,
                    Transaction.account_id == account.id,
                    Transaction.fingerprint.is_(None),
                    Transaction.date >= min(dates) - dt.timedelta(days=3),
                    Transaction.date <= max(dates) + dt.timedelta(days=3),
                )
            )
        )

    matcher = _BillMatcher(db, user)
    out_rows = []
    for i, (row, o, fp) in enumerate(zip(statement.rows, occ, fps)):
        bill, bill_paid = matcher.match(row, account.id if account else None, rule_by_row.get(i))
        if bill and not bill_paid:
            row.category, row.is_transfer = bill.category, bill.is_transfer
        # Já lançado à mão (ou marcado como pago na lista de contas fixas)?
        similar = next(
            (
                t for t in manual
                if t.amount_cents == row.amount_cents and abs((t.date - row.date).days) <= 3
            ),
            None,
        )
        duplicate = fp in existing
        out_rows.append({
            "date": row.date,
            "description": row.description,
            "merchant": row.merchant,
            "amount_cents": row.amount_cents,
            "category": row.category,
            "confidence": round(row.confidence, 2),
            "category_source": row.category_source,
            "is_transfer": row.is_transfer,
            "is_fee": row.is_fee,
            "is_subscription": row.is_subscription,
            "installment_current": row.installment_current,
            "installment_total": row.installment_total,
            "external_id": row.external_id,
            "occurrence": o,
            "duplicate": duplicate,
            "similar_to": similar.description if similar else None,
            "bill_id": bill.id if bill and not bill_paid else None,
            "bill_name": bill.name if bill else None,
            "bill_already_paid": bill_paid,
            # Sugestão do que salvar: fora o que já existe no sistema.
            "selected": not duplicate and similar is None and not bill_paid,
        })

    return {
        "account_id": account.id if account else None,
        "external_account_id": statement.external_account_id,
        "source": statement.source,
        "kind": statement.kind,
        "filename": filename[:255],
        "file_sha256": sha,
        "period_start": statement.period_start,
        "period_end": statement.period_end,
        "statement_total_cents": statement.statement_total_cents,
        "details": statement.details,
        "checks": checks,
        "rows": out_rows,
    }


# --- Confirmar --------------------------------------------------------------------


def commit(db: Session, user: User, body) -> dict:
    account = _find_account(db, user, body.account_id, None)
    if not account.active:
        raise ConflictError("Conta arquivada")
    if db.scalar(
        select(FinanceImport.id).where(
            FinanceImport.user_id == user.id, FinanceImport.file_sha256 == body.file_sha256
        )
    ):
        raise ConflictError("Este arquivo já foi importado")

    # Primeiro upload desta conta: guarda como o banco a identifica.
    if body.external_account_id and account.external_id is None:
        taken = db.scalar(
            select(FinanceAccount.id).where(
                FinanceAccount.user_id == user.id,
                FinanceAccount.external_id == body.external_account_id,
            )
        )
        if taken is None:
            account.external_id = body.external_account_id[:64]

    imp = FinanceImport(
        user_id=user.id,
        account_id=account.id,
        source=body.source,
        filename=body.filename,
        file_sha256=body.file_sha256,
        period_start=body.period_start,
        period_end=body.period_end,
        statement_total_cents=body.statement_total_cents,
        rows_count=len(body.rows),
        details=body.details or {},
    )
    db.add(imp)
    db.flush()

    # O fingerprint é recalculado aqui, nunca aceito do cliente.
    fps = [
        fingerprint(str(account.id), r.date.isoformat(), r.amount_cents, r.description, r.external_id, r.occurrence)
        for r in body.rows
    ]
    existing = set(
        db.scalars(
            select(Transaction.fingerprint).where(
                Transaction.user_id == user.id, Transaction.fingerprint.in_(fps)
            )
        )
    )
    matcher = _BillMatcher(db, user)
    created = skipped = linked = 0
    learn: dict[str, tuple[str, bool, uuid.UUID | None]] = {}

    for row, fp in zip(body.rows, fps):
        if fp in existing:
            skipped += 1
            continue
        existing.add(fp)
        bill_id = bill_month = None
        if row.bill_id is not None:
            bill = matcher.bills.get(row.bill_id)
            month = _first_day(row.date)
            if bill and _bill_runs(bill, month) and (bill.id, month) not in matcher.paid:
                bill_id, bill_month = bill.id, month
                matcher.paid.add((bill.id, month))
                linked += 1
        db.add(
            Transaction(
                user_id=user.id,
                account_id=account.id,
                import_id=imp.id,
                date=row.date,
                description=row.description,
                merchant=row.merchant,
                amount_cents=row.amount_cents,
                category=row.category,
                is_transfer=row.is_transfer,
                is_fee=row.is_fee,
                is_subscription=row.is_subscription,
                installment_current=row.installment_current,
                installment_total=row.installment_total,
                fingerprint=fp,
                bill_id=bill_id,
                bill_month=bill_month,
            )
        )
        created += 1
        if row.learn_rule:
            pattern = rule_pattern(row.merchant or row.description)
            if len(pattern) >= 3:
                learn[pattern] = (row.category, row.is_transfer, bill_id or row.bill_id)

    rules = {
        r.pattern: r
        for r in db.scalars(
            select(FinanceRule).where(FinanceRule.user_id == user.id, FinanceRule.pattern.in_(learn))
        )
    }
    for pattern, (category, is_transfer, bill_id) in learn.items():
        rule = rules.get(pattern) or FinanceRule(user_id=user.id, pattern=pattern)
        rule.category, rule.is_transfer = category, is_transfer
        rule.bill_id = bill_id if bill_id in matcher.bills else None
        db.add(rule)

    imp.rows_count = created
    db.commit()
    return {
        "import_id": imp.id,
        "created": created,
        "skipped_duplicates": skipped,
        "bills_linked": linked,
        "rules_learned": len(learn),
    }
