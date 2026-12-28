import { useState, type FormEvent } from "react";

import { api, errorMessage } from "../../api";
import { CheckIcon, PlusIcon } from "../../components/icons";
import { useSubmit } from "../../hooks/useSubmit";
import { currentMonth, formatDayMonth, todayISO } from "../../lib/dates";
import {
  ACCOUNT_SCOPE_LABEL,
  BILL_KIND_LABEL,
  EXPENSE_CATEGORIES,
  FINANCE_CATEGORY_LABEL,
} from "../../lib/labels";
import { centsToInput, formatBRL, parseBRL } from "../../lib/money";
import type { Bill, BillCategory, BillKind, FinanceAccount, MonthBill } from "../../types";

// --- Lista do mês ---------------------------------------------------------------

type SectionProps = {
  bills: MonthBill[];
  accountById: Map<string, FinanceAccount>;
  month: string;
  onChanged: () => void;
  onEdit: (bill: Bill | null) => void;
  // Conta variável: abre o formulário para informar o valor do mês.
  onPayVariable: (item: MonthBill) => void;
};

export function BillsSection({ bills, accountById, month, onChanged, onEdit, onPayVariable }: SectionProps) {
  const [pending, setPending] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const today = todayISO();

  const paid = bills.filter((b) => b.payment);
  const missing = bills
    .filter((b) => !b.payment)
    .reduce((sum, b) => sum + b.bill.amount_cents, 0);

  async function toggle(item: MonthBill) {
    if (!item.payment && item.bill.kind === "variavel") {
      onPayVariable(item);
      return;
    }
    setPending(item.bill.id);
    setError(null);
    try {
      if (item.payment) {
        // Desmarcar = apagar o lançamento do pagamento. "Pago" é só isso: não
        // existe um status separado que possa discordar dos lançamentos.
        await api(`/finance/transactions/${item.payment.transaction_id}`, { method: "DELETE" });
      } else {
        await api(`/finance/bills/${item.bill.id}/payments`, {
          method: "POST",
          body: JSON.stringify({ month }),
        });
      }
      onChanged();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setPending(null);
    }
  }

  return (
    <section className="section">
      <div className="section-header">
        <div>
          <h2>Contas do mês</h2>
          {bills.length > 0 && (
            <p className="hint">
              {paid.length} de {bills.length} pagas
              {missing > 0 && <> · falta pagar {formatBRL(missing)} (previsto)</>}
            </p>
          )}
        </div>
        <button className="link-button" onClick={() => onEdit(null)}>
          <PlusIcon />
          Nova conta fixa
        </button>
      </div>

      {error && (
        <div className="alert" role="alert">
          {error}
        </div>
      )}

      {bills.length === 0 ? (
        <p className="hint">
          Cadastre o que se repete todo mês: aluguel, luz, internet, empréstimos, aposentadoria. Aí é só marcar
          como pago.
        </p>
      ) : (
        <ul className="list">
          {bills.map((item) => {
            const { bill, payment } = item;
            const overdue = !payment && item.due_date < today;
            const account = accountById.get(bill.account_id);
            return (
              <li key={bill.id} className={`bill-row${payment ? " is-paid" : ""}`}>
                <button
                  className="check bill-check"
                  role="checkbox"
                  aria-checked={payment !== null}
                  aria-label={`${bill.name}: ${payment ? "paga" : "marcar como paga"}`}
                  disabled={pending === bill.id}
                  onClick={() => toggle(item)}
                >
                  <span className="check-box">{payment && <CheckIcon />}</span>
                </button>
                <button className="bill-main" onClick={() => onEdit(bill)}>
                  <span className="row-title">{bill.name}</span>
                  <span className="row-meta hint">
                    <span className={overdue ? "text-error" : undefined}>
                      {payment
                        ? `pago ${formatDayMonth(payment.date)}`
                        : `${overdue ? "venceu" : "vence"} ${formatDayMonth(item.due_date)}`}
                    </span>
                    · {account?.name ?? "Conta"}
                    <span className="tag tag-muted">{BILL_KIND_LABEL[bill.kind]}</span>
                    {item.remaining_months !== null && (
                      <span className="tag">
                        {item.remaining_months === 1 ? "última parcela" : `faltam ${item.remaining_months}`}
                      </span>
                    )}
                    {bill.is_transfer && <span className="tag tag-muted">fatura</span>}
                  </span>
                </button>
                <span className="bill-amount">
                  <span className="amount">{formatBRL(payment ? payment.amount_cents : bill.amount_cents)}</span>
                  {!payment && <span className="hint">previsto</span>}
                </span>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

// --- Cadastro / edição ----------------------------------------------------------

const MONTH_NAMES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"];

type FormProps = {
  bill: Bill | null;
  accounts: FinanceAccount[];
  // Mês que está na tela: uma conta nova começa nele.
  month: string;
  onSaved: () => void;
};

export function BillForm({ bill, accounts, month, onSaved }: FormProps) {
  const [name, setName] = useState(bill?.name ?? "");
  const [amount, setAmount] = useState(bill ? centsToInput(bill.amount_cents) : "");
  const [accountId, setAccountId] = useState(bill?.account_id ?? accounts[0]?.id ?? "");
  const [category, setCategory] = useState<BillCategory>(bill?.category ?? "moradia");
  const [kind, setKind] = useState<BillKind>(bill?.kind ?? "fixo");
  const [dueDay, setDueDay] = useState(String(bill?.due_day ?? 10));
  const [isTransfer, setIsTransfer] = useState(bill?.is_transfer ?? false);
  const [hasEnd, setHasEnd] = useState(bill?.ends_month != null);
  // Mês e ano em selects separados: <input type="month"> não funciona no
  // Safari do Mac.
  const [endYear, endMonth] = (bill?.ends_month ?? currentMonth()).split("-");
  const [end, setEnd] = useState({ year: endYear, month: endMonth });
  const { saving, error, send } = useSubmit(onSaved);

  const cents = parseBRL(amount);
  const day = Number(dueDay);
  const valid = name.trim() && cents !== null && accountId && day >= 1 && day <= 31;
  const thisYear = Number(currentMonth().slice(0, 4));
  const years = Array.from({ length: 11 }, (_, i) => String(thisYear + i));

  function handleSubmit(event: FormEvent) {
    event.preventDefault();
    const body = {
      name: name.trim(),
      amount_cents: cents,
      account_id: accountId,
      category,
      kind,
      due_day: day,
      is_transfer: isTransfer,
      ends_month: hasEnd ? `${end.year}-${end.month}` : null,
    };
    if (bill) send(`/finance/bills/${bill.id}`, "PATCH", body);
    else send("/finance/bills", "POST", { ...body, starts_month: month });
  }

  return (
    <form className="form" onSubmit={handleSubmit}>
      {error && (
        <div className="alert" role="alert">
          {error}
        </div>
      )}

      <div className="field">
        <label htmlFor="bill-name">Nome</label>
        <input
          id="bill-name"
          className="input"
          maxLength={100}
          autoFocus={!bill}
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="Ex.: Aluguel"
        />
      </div>

      <fieldset className="field">
        <legend>Valor</legend>
        <div className="segmented segmented-2">
          {(Object.keys(BILL_KIND_LABEL) as BillKind[]).map((k) => (
            <button
              key={k}
              type="button"
              className="day-toggle"
              aria-pressed={kind === k}
              onClick={() => setKind(k)}
            >
              {k === "fixo" ? "Fixo (igual todo mês)" : "Variável (muda)"}
            </button>
          ))}
        </div>
      </fieldset>

      <div className="form-row">
        <div className="field">
          <label htmlFor="bill-amount">{kind === "fixo" ? "Valor (R$)" : "Valor médio (R$)"}</label>
          <input
            id="bill-amount"
            className="input"
            inputMode="decimal"
            value={amount}
            onChange={(e) => setAmount(e.target.value)}
            placeholder="0,00"
          />
        </div>
        <div className="field">
          <label htmlFor="bill-day">Dia do vencimento</label>
          <input
            id="bill-day"
            className="input"
            type="number"
            min={1}
            max={31}
            value={dueDay}
            onChange={(e) => setDueDay(e.target.value)}
          />
        </div>
      </div>

      <div className="form-row">
        <div className="field">
          <label htmlFor="bill-account">Paga pela conta</label>
          <select
            id="bill-account"
            className="input"
            value={accountId}
            onChange={(e) => setAccountId(e.target.value)}
          >
            {accounts.map((a) => (
              <option key={a.id} value={a.id}>
                {a.name} ({ACCOUNT_SCOPE_LABEL[a.scope]})
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="bill-category">Categoria</label>
          <select
            id="bill-category"
            className="input"
            value={category}
            onChange={(e) => setCategory(e.target.value as BillCategory)}
          >
            {Object.entries(EXPENSE_CATEGORIES).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
            <option value="investimentos">{FINANCE_CATEGORY_LABEL.investimentos}</option>
            <option value="outros">Outros</option>
          </select>
        </div>
      </div>

      <label className="toggle">
        <input type="checkbox" checked={hasEnd} onChange={(e) => setHasEnd(e.target.checked)} />
        Tem data para acabar (empréstimo, parcelamento)
      </label>

      {hasEnd && (
        <div className="form-row">
          <div className="field">
            <label htmlFor="bill-end-month">Último mês</label>
            <select
              id="bill-end-month"
              className="input"
              value={end.month}
              onChange={(e) => setEnd({ ...end, month: e.target.value })}
            >
              {MONTH_NAMES.map((label, i) => (
                <option key={label} value={String(i + 1).padStart(2, "0")}>
                  {label}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="bill-end-year">Ano</label>
            <select
              id="bill-end-year"
              className="input"
              value={end.year}
              onChange={(e) => setEnd({ ...end, year: e.target.value })}
            >
              {years.map((y) => (
                <option key={y} value={y}>
                  {y}
                </option>
              ))}
            </select>
          </div>
        </div>
      )}

      <label className="toggle">
        <input type="checkbox" checked={isTransfer} onChange={(e) => setIsTransfer(e.target.checked)} />
        É pagamento de fatura de cartão (transferência: os gastos são as compras da fatura)
      </label>

      <div className="form-actions">
        {bill && (
          <button
            type="button"
            className="button button-ghost"
            disabled={saving}
            onClick={() => send(`/finance/bills/${bill.id}`, "PATCH", { active: !bill.active })}
          >
            {bill.active ? "Arquivar" : "Reativar"}
          </button>
        )}
        <button className="button" type="submit" disabled={!valid || saving}>
          {saving ? "Salvando…" : "Salvar"}
        </button>
      </div>
    </form>
  );
}

// --- Pagamento de conta variável ------------------------------------------------

export function PayForm({ item, month, onSaved }: { item: MonthBill; month: string; onSaved: () => void }) {
  const [amount, setAmount] = useState(centsToInput(item.bill.amount_cents));
  const [date, setDate] = useState(month === currentMonth() ? todayISO() : item.due_date);
  const { saving, error, send } = useSubmit(onSaved);
  const cents = parseBRL(amount);

  function handleSubmit(event: FormEvent) {
    event.preventDefault();
    send(`/finance/bills/${item.bill.id}/payments`, "POST", { month, amount_cents: cents, date });
  }

  return (
    <form className="form" onSubmit={handleSubmit}>
      {error && (
        <div className="alert" role="alert">
          {error}
        </div>
      )}
      <p className="hint">Previsto: {formatBRL(item.bill.amount_cents)}. Informe o valor que veio neste mês.</p>
      <div className="form-row">
        <div className="field">
          <label htmlFor="pay-amount">Valor pago (R$)</label>
          <input
            id="pay-amount"
            className="input"
            inputMode="decimal"
            autoFocus
            value={amount}
            onChange={(e) => setAmount(e.target.value)}
          />
        </div>
        <div className="field">
          <label htmlFor="pay-date">Data</label>
          <input
            id="pay-date"
            type="date"
            className="input"
            value={date}
            onChange={(e) => setDate(e.target.value)}
          />
        </div>
      </div>
      <div className="form-actions">
        <button className="button" type="submit" disabled={cents === null || !date || saving}>
          {saving ? "Salvando…" : "Marcar como paga"}
        </button>
      </div>
    </form>
  );
}
