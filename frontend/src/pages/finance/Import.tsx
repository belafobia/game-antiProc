import { useState, type FormEvent } from "react";

import { api, errorMessage } from "../../api";
import { useResource } from "../../hooks/useResource";
import { formatDayMonth, formatFullDate } from "../../lib/dates";
import {
  ACCOUNT_SCOPE_LABEL,
  EXPENSE_CATEGORIES,
  FINANCE_CATEGORY_LABEL,
  INCOME_CATEGORIES,
} from "../../lib/labels";
import { formatBRL } from "../../lib/money";
import type {
  FinanceAccount,
  FinanceCategory,
  ImportPreview,
  ImportResult,
  ImportRow,
  MonthBill,
} from "../../types";

// --- 1. Enviar o arquivo ------------------------------------------------------------

export function UploadForm({
  accounts,
  onPreview,
}: {
  accounts: FinanceAccount[];
  onPreview: (preview: ImportPreview) => void;
}) {
  const [file, setFile] = useState<File | null>(null);
  const [accountId, setAccountId] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const isPdf = file?.name.toLowerCase().endsWith(".pdf");

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    if (!file) return;
    const form = new FormData();
    form.append("file", file);
    if (accountId) form.append("account_id", accountId);
    setSending(true);
    setError(null);
    try {
      onPreview(await api<ImportPreview>("/finance/imports/preview", { method: "POST", body: form }));
    } catch (err) {
      setError(errorMessage(err));
      setSending(false);
    }
  }

  return (
    <form className="form" onSubmit={handleSubmit}>
      {error && (
        <div className="alert" role="alert">
          {error}
        </div>
      )}
      <p className="hint">
        OFX (Nubank) ou PDF (Itaú). Nada é salvo agora: primeiro você revisa o que foi lido. O arquivo não fica
        guardado.
      </p>

      <div className="field">
        <label htmlFor="import-file">Arquivo</label>
        <input
          id="import-file"
          className="input"
          type="file"
          accept=".ofx,.pdf,application/pdf"
          onChange={(e) => setFile(e.target.files?.[0] ?? null)}
        />
      </div>

      <div className="field">
        <label htmlFor="import-account">Conta</label>
        <select
          id="import-account"
          className="input"
          value={accountId}
          onChange={(e) => setAccountId(e.target.value)}
        >
          <option value="">Reconhecer pelo arquivo</option>
          {accounts.map((a) => (
            <option key={a.id} value={a.id}>
              {a.name} ({ACCOUNT_SCOPE_LABEL[a.scope]})
            </option>
          ))}
        </select>
        <span className="hint">Na primeira vez de cada conta, escolha. Depois o sistema reconhece sozinho.</span>
      </div>

      {sending && (
        <p className="status status-muted" role="status">
          {isPdf
            ? "Lendo o PDF com o Gemini… extratos longos levam até 2 minutos."
            : "Lendo o arquivo e categorizando…"}
        </p>
      )}

      <div className="form-actions">
        <button className="button" type="submit" disabled={!file || sending}>
          {sending ? "Lendo…" : "Ler arquivo"}
        </button>
      </div>
    </form>
  );
}

// --- 2. Revisar e salvar -------------------------------------------------------------

type Row = ImportRow & { learn_rule: boolean };

// Precisa de um olhar: categoria incerta, duplicata, parecido com algo lançado.
const needsAttention = (r: Row) =>
  r.duplicate ||
  r.similar_to !== null ||
  r.bill_already_paid ||
  (r.category_source === "gemini" && r.confidence < 0.7) ||
  (r.category === "outros" && !r.is_transfer);

export function ImportReview({
  preview,
  accounts,
  onDone,
  onCancel,
}: {
  preview: ImportPreview;
  accounts: FinanceAccount[];
  onDone: (result: ImportResult) => void;
  onCancel: () => void;
}) {
  const [rows, setRows] = useState<Row[]>(() => preview.rows.map((r) => ({ ...r, learn_rule: false })));
  const [accountId, setAccountId] = useState(preview.account_id ?? "");
  const [onlyAttention, setOnlyAttention] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Contas fixas do último mês do arquivo: para ligar um Pix ao aluguel etc.
  const billMonth = (preview.period_end ?? preview.rows.at(-1)?.date ?? "").slice(0, 7);
  const bills = useResource<MonthBill[]>(`/finance/bills?month=${billMonth}`);

  const selected = rows.filter((r) => r.selected);
  const attention = rows.filter(needsAttention).length;
  const visible = rows.map((r, i) => [r, i] as const).filter(([r]) => !onlyAttention || needsAttention(r));

  function update(index: number, changes: Partial<Row>) {
    setRows((current) => current.map((r, i) => (i === index ? { ...r, ...changes } : r)));
  }

  function changeBill(index: number, billId: string) {
    const bill = bills.data?.find((b) => b.bill.id === billId)?.bill;
    update(index, {
      bill_id: bill?.id ?? null,
      bill_name: bill?.name ?? null,
      bill_already_paid: false,
      ...(bill ? { category: bill.category, is_transfer: bill.is_transfer } : {}),
      // Ligou a uma conta fixa: lembrar ("Pix para a Fulana" = Aluguel).
      learn_rule: true,
    });
  }

  async function save() {
    setSaving(true);
    setError(null);
    try {
      const result = await api<ImportResult>("/finance/imports", {
        method: "POST",
        body: JSON.stringify({
          account_id: accountId,
          source: preview.source,
          filename: preview.filename,
          file_sha256: preview.file_sha256,
          external_account_id: preview.external_account_id,
          period_start: preview.period_start,
          period_end: preview.period_end,
          statement_total_cents: preview.statement_total_cents,
          details: preview.details,
          rows: selected.map((r) => ({
            date: r.date,
            description: r.description,
            merchant: r.merchant,
            amount_cents: r.amount_cents,
            category: r.category,
            is_transfer: r.is_transfer,
            is_fee: r.is_fee,
            is_subscription: r.is_subscription,
            installment_current: r.installment_current,
            installment_total: r.installment_total,
            external_id: r.external_id,
            occurrence: r.occurrence,
            bill_id: r.bill_id,
            learn_rule: r.learn_rule,
          })),
        }),
      });
      onDone(result);
    } catch (err) {
      setError(errorMessage(err));
      setSaving(false);
    }
  }

  const total = selected.filter((r) => !r.is_transfer).reduce((sum, r) => sum + r.amount_cents, 0);

  return (
    <section className="import-review">
      <header className="page-header">
        <div>
          <h1>Revisar importação</h1>
          <p className="hint">
            {preview.filename}
            {preview.period_start && preview.period_end && (
              <>
                {" "}
                · {formatFullDate(preview.period_start)} a {formatFullDate(preview.period_end)}
              </>
            )}
          </p>
        </div>
      </header>

      {error && (
        <div className="alert" role="alert">
          {error}
        </div>
      )}

      <ul className="import-checks">
        {preview.checks.map((c) => (
          <li key={c.message} className={c.ok === false ? "is-bad" : c.ok ? "is-ok" : ""}>
            {c.ok === false ? "⚠" : c.ok ? "✓" : "•"} {c.message}
          </li>
        ))}
      </ul>

      <div className="form-row">
        <div className="field">
          <label htmlFor="review-account">Conta</label>
          <select
            id="review-account"
            className="input"
            value={accountId}
            onChange={(e) => setAccountId(e.target.value)}
          >
            <option value="" disabled>
              Escolha a conta
            </option>
            {accounts.map((a) => (
              <option key={a.id} value={a.id}>
                {a.name} ({ACCOUNT_SCOPE_LABEL[a.scope]})
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <span className="field-title">Mostrar</span>
          <div className="segmented segmented-2">
            <button
              type="button"
              className="day-toggle"
              aria-pressed={!onlyAttention}
              onClick={() => setOnlyAttention(false)}
            >
              Todos ({rows.length})
            </button>
            <button
              type="button"
              className="day-toggle"
              aria-pressed={onlyAttention}
              onClick={() => setOnlyAttention(true)}
            >
              Para conferir ({attention})
            </button>
          </div>
        </div>
      </div>

      <ul className="import-rows">
        {visible.map(([r, i]) => (
          <li key={i} className={`import-row${r.selected ? "" : " is-off"}`}>
            <input
              type="checkbox"
              className="import-check"
              checked={r.selected}
              aria-label={`Salvar ${r.merchant ?? r.description}`}
              onChange={(e) => update(i, { selected: e.target.checked })}
            />
            <div className="import-main">
              <div className="import-title">
                <span className="row-title">{r.merchant ?? r.description}</span>
                <span className={`amount${r.amount_cents > 0 ? " is-income" : ""}`}>
                  {r.amount_cents > 0 ? "+" : ""}
                  {formatBRL(r.amount_cents)}
                </span>
              </div>
              <span className="hint import-desc">
                {formatDayMonth(r.date)} · {r.description}
              </span>
              <div className="import-controls">
                <select
                  className="input input-small"
                  aria-label="Categoria"
                  value={r.category}
                  onChange={(e) =>
                    update(i, { category: e.target.value as FinanceCategory, learn_rule: true })
                  }
                >
                  <optgroup label="Gastos">
                    {Object.entries(EXPENSE_CATEGORIES).map(([v, l]) => (
                      <option key={v} value={v}>
                        {l}
                      </option>
                    ))}
                  </optgroup>
                  <optgroup label="Entradas">
                    {Object.entries(INCOME_CATEGORIES).map(([v, l]) => (
                      <option key={v} value={v}>
                        {l}
                      </option>
                    ))}
                  </optgroup>
                  <option value="investimentos">{FINANCE_CATEGORY_LABEL.investimentos}</option>
                  <option value="outros">Outros</option>
                </select>
                {r.amount_cents < 0 && (bills.data?.length ?? 0) > 0 && (
                  <select
                    className="input input-small"
                    aria-label="Conta fixa"
                    value={r.bill_id ?? ""}
                    onChange={(e) => changeBill(i, e.target.value)}
                  >
                    <option value="">Não é conta fixa</option>
                    {bills.data!.map((b) => (
                      <option key={b.bill.id} value={b.bill.id}>
                        Paga: {b.bill.name}
                      </option>
                    ))}
                  </select>
                )}
                <label className="toggle import-toggle">
                  <input
                    type="checkbox"
                    checked={r.is_transfer}
                    onChange={(e) => update(i, { is_transfer: e.target.checked, learn_rule: true })}
                  />
                  transferência
                </label>
              </div>
              <div className="row-meta">
                {r.duplicate && <span className="tag tag-warn">já importado</span>}
                {r.similar_to && <span className="tag tag-warn">parecido com "{r.similar_to}"</span>}
                {r.bill_already_paid && <span className="tag tag-warn">{r.bill_name} já está paga no mês</span>}
                {r.category_source === "gemini" && r.confidence < 0.7 && (
                  <span className="tag tag-warn">confira a categoria</span>
                )}
                {r.category_source === "regra" && <span className="tag tag-muted">regra sua</span>}
                {r.installment_total && (
                  <span className="tag">
                    parcela {r.installment_current}/{r.installment_total}
                  </span>
                )}
                {r.is_subscription && <span className="tag">assinatura</span>}
                {r.is_fee && <span className="tag tag-warn">tarifa/juros</span>}
                {r.learn_rule && <span className="tag tag-muted">vou lembrar</span>}
              </div>
            </div>
          </li>
        ))}
      </ul>

      <div className="import-footer">
        <span className="hint">
          {selected.length} de {rows.length} selecionados · líquido {formatBRL(total)} (sem transferências)
        </span>
        <div className="form-actions">
          <button className="button button-ghost" disabled={saving} onClick={onCancel}>
            Cancelar
          </button>
          <button className="button" disabled={!accountId || selected.length === 0 || saving} onClick={save}>
            {saving ? "Salvando…" : `Salvar ${selected.length} lançamentos`}
          </button>
        </div>
      </div>
    </section>
  );
}
