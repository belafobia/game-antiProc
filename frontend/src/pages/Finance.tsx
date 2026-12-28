import { useState, type FormEvent } from "react";

import { Dialog } from "../components/Dialog";
import { ChevronLeftIcon, ChevronRightIcon, PlusIcon } from "../components/icons";
import { LoadError, Loading } from "../components/PageState";
import { useResource } from "../hooks/useResource";
import { useSubmit } from "../hooks/useSubmit";
import { addMonths, currentMonth, formatDayMonth, formatMonthYear, todayISO } from "../lib/dates";
import {
  ACCOUNT_KIND_LABEL,
  ACCOUNT_SCOPE_LABEL,
  EXPENSE_CATEGORIES,
  FINANCE_CATEGORY_LABEL,
  INCOME_CATEGORIES,
} from "../lib/labels";
import { centsToInput, formatBRL, parseBRL } from "../lib/money";
import type {
  AccountKind,
  AccountScope,
  Bill,
  FinanceAccount,
  FinanceCategory,
  FinanceSummary,
  ImportPreview,
  ImportResult,
  MonthBill,
  ProjectionMonth,
  Transaction,
} from "../types";
import { BillForm, BillsSection, PayForm } from "./finance/Bills";
import { ImportReview, UploadForm } from "./finance/Import";
import { Projection } from "./finance/Projection";

type ScopeFilter = AccountScope | "todos";

type Editing =
  | { kind: "transaction"; transaction: Transaction | null }
  | { kind: "account"; account: FinanceAccount | null }
  | { kind: "bill"; bill: Bill | null }
  | { kind: "pay"; item: MonthBill }
  | { kind: "goal" }
  | { kind: "upload" }
  | null;

export function FinancePage() {
  const [month, setMonth] = useState(currentMonth);
  const [scope, setScope] = useState<ScopeFilter>("todos");
  const [editing, setEditing] = useState<Editing>(null);
  // Arquivo lido, esperando revisão. Enquanto existe, a página mostra a revisão.
  const [preview, setPreview] = useState<ImportPreview | null>(null);
  const [lastImport, setLastImport] = useState<ImportResult | null>(null);

  // Arquivadas também: lançamentos antigos ainda precisam mostrar o nome da conta.
  const accounts = useResource<FinanceAccount[]>("/finance/accounts?include_archived=true");
  const summary = useResource<FinanceSummary>(
    `/finance/summary?month=${month}${scope === "todos" ? "" : `&scope=${scope}`}`,
  );
  const transactions = useResource<Transaction[]>(`/finance/transactions?month=${month}`);
  const bills = useResource<MonthBill[]>(`/finance/bills?month=${month}`);
  // Sempre a partir do mês atual: projeção é sobre o futuro, não o mês na tela.
  const projection = useResource<ProjectionMonth[]>("/finance/projection?months=12");
  const resources = [accounts, summary, transactions, bills, projection];

  const accountById = new Map((accounts.data ?? []).map((a) => [a.id, a]));
  const activeAccounts = (accounts.data ?? []).filter((a) => a.active);
  // O resumo já vem filtrado pela API; a lista é filtrada aqui, pela conta.
  const inScope = (accountId: string) => scope === "todos" || accountById.get(accountId)?.scope === scope;
  const visibleTransactions = (transactions.data ?? []).filter((t) => inScope(t.account_id));
  const visibleBills = (bills.data ?? []).filter((b) => inScope(b.bill.account_id));

  function reloadAll() {
    resources.forEach((r) => r.reload());
  }

  function handleSaved() {
    setEditing(null);
    reloadAll();
  }

  if (preview) {
    return (
      <ImportReview
        preview={preview}
        accounts={activeAccounts}
        onCancel={() => setPreview(null)}
        onDone={(result) => {
          setPreview(null);
          setLastImport(result);
          reloadAll();
        }}
      />
    );
  }

  const error = resources.find((r) => r.error)?.error ?? null;
  const firstLoad = resources.some((r) => !r.data);
  const isCurrentMonth = month === currentMonth();

  return (
    <>
      <header className="page-header">
        <div>
          <h1>Finanças</h1>
          <p className="hint">{capitalize(formatMonthYear(`${month}-01`))}</p>
        </div>
        <div className="week-nav">
          {!isCurrentMonth && (
            <button className="button button-ghost" onClick={() => setMonth(currentMonth())}>
              Este mês
            </button>
          )}
          <button
            className="icon-button"
            aria-label="Mês anterior"
            onClick={() => setMonth(addMonths(month, -1))}
          >
            <ChevronLeftIcon />
          </button>
          <button
            className="icon-button"
            aria-label="Próximo mês"
            onClick={() => setMonth(addMonths(month, 1))}
          >
            <ChevronRightIcon />
          </button>
        </div>
      </header>

      <div className="segmented segmented-3" role="group" aria-label="Filtrar por PF ou PJ">
        {(["todos", "pf", "pj"] as const).map((s) => (
          <button
            key={s}
            type="button"
            className="day-toggle"
            aria-pressed={scope === s}
            onClick={() => setScope(s)}
          >
            {s === "todos" ? "Tudo" : ACCOUNT_SCOPE_LABEL[s]}
          </button>
        ))}
      </div>

      {error && firstLoad ? (
        <LoadError message={error} onRetry={reloadAll} />
      ) : firstLoad ? (
        <Loading />
      ) : accounts.data!.length === 0 ? (
        <div className="empty">
          <h2>Comece pelas suas contas</h2>
          <p className="hint">
            Cadastre cada conta corrente e cartão de crédito. Todo lançamento pertence a uma conta, e cada
            conta é PF ou PJ.
          </p>
          <button className="button" onClick={() => setEditing({ kind: "account", account: null })}>
            <PlusIcon />
            Nova conta
          </button>
        </div>
      ) : (
        <div className={resources.some((r) => r.loading) ? "finance is-loading" : "finance"}>
          {lastImport && (
            <div className="alert alert-dismissable alert-ok" role="status">
              <span>
                {lastImport.created} lançamentos importados
                {lastImport.skipped_duplicates > 0 && `, ${lastImport.skipped_duplicates} já existiam`}
                {lastImport.bills_linked > 0 && `, ${lastImport.bills_linked} contas fixas marcadas como pagas`}
                {lastImport.rules_learned > 0 && `, ${lastImport.rules_learned} regras aprendidas`}.
              </span>
              <button className="icon-button" aria-label="Fechar aviso" onClick={() => setLastImport(null)}>
                ×
              </button>
            </div>
          )}
          <SummaryCards summary={summary.data!} onEditGoal={() => setEditing({ kind: "goal" })} />

          <BillsSection
            bills={visibleBills}
            accountById={accountById}
            month={month}
            onChanged={reloadAll}
            onEdit={(bill) => setEditing({ kind: "bill", bill })}
            onPayVariable={(item) => setEditing({ kind: "pay", item })}
          />

          <CategoryBars summary={summary.data!} />

          <Projection months={projection.data!} />

          <section className="section">
            <div className="section-header">
              <h2>Lançamentos</h2>
              <div className="section-actions">
                <button
                  className="button button-ghost"
                  disabled={activeAccounts.length === 0}
                  onClick={() => setEditing({ kind: "upload" })}
                >
                  Importar extrato/fatura
                </button>
                <button
                  className="button"
                  disabled={activeAccounts.length === 0}
                  onClick={() => setEditing({ kind: "transaction", transaction: null })}
                >
                  <PlusIcon />
                  Novo lançamento
                </button>
              </div>
            </div>
            {visibleTransactions.length === 0 ? (
              <p className="hint">Nenhum lançamento neste mês.</p>
            ) : (
              <ul className="list">
                {visibleTransactions.map((t) => (
                  <li key={t.id}>
                    <TransactionRow
                      transaction={t}
                      account={accountById.get(t.account_id)}
                      onClick={() => setEditing({ kind: "transaction", transaction: t })}
                    />
                  </li>
                ))}
              </ul>
            )}
          </section>

          <AccountsSection
            accounts={accounts.data!.filter((a) => scope === "todos" || a.scope === scope)}
            summary={summary.data!}
            onEdit={(account) => setEditing({ kind: "account", account })}
          />
        </div>
      )}

      <Dialog
        open={editing?.kind === "transaction"}
        title={editing?.kind === "transaction" && editing.transaction ? "Editar lançamento" : "Novo lançamento"}
        onClose={() => setEditing(null)}
      >
        {editing?.kind === "transaction" && (
          <TransactionForm
            transaction={editing.transaction}
            accounts={activeAccounts}
            archivedAccount={editing.transaction ? accountById.get(editing.transaction.account_id) : undefined}
            defaultDate={isCurrentMonth ? todayISO() : `${month}-01`}
            onSaved={handleSaved}
          />
        )}
      </Dialog>

      <Dialog
        open={editing?.kind === "account"}
        title={editing?.kind === "account" && editing.account ? "Editar conta" : "Nova conta"}
        onClose={() => setEditing(null)}
      >
        {editing?.kind === "account" && <AccountForm account={editing.account} onSaved={handleSaved} />}
      </Dialog>

      <Dialog
        open={editing?.kind === "bill"}
        title={editing?.kind === "bill" && editing.bill ? "Editar conta fixa" : "Nova conta fixa"}
        onClose={() => setEditing(null)}
      >
        {editing?.kind === "bill" && (
          <BillForm bill={editing.bill} accounts={activeAccounts} month={month} onSaved={handleSaved} />
        )}
      </Dialog>

      <Dialog
        open={editing?.kind === "pay"}
        title={editing?.kind === "pay" ? editing.item.bill.name : "Pagar"}
        onClose={() => setEditing(null)}
      >
        {editing?.kind === "pay" && <PayForm item={editing.item} month={month} onSaved={handleSaved} />}
      </Dialog>

      <Dialog open={editing?.kind === "upload"} title="Importar extrato ou fatura" onClose={() => setEditing(null)}>
        {editing?.kind === "upload" && (
          <UploadForm
            accounts={activeAccounts}
            onPreview={(p) => {
              setEditing(null);
              setPreview(p);
            }}
          />
        )}
      </Dialog>

      <Dialog open={editing?.kind === "goal"} title="Meta de investimento" onClose={() => setEditing(null)}>
        {editing?.kind === "goal" && (
          <GoalForm goalCents={summary.data?.investment_goal_cents ?? null} onSaved={handleSaved} />
        )}
      </Dialog>
    </>
  );
}

// --- Dashboard ---------------------------------------------------------------

// "dezembro de 2026" -> "Dezembro de 2026". O text-transform: capitalize do
// CSS poria maiúscula em toda palavra ("Dezembro De 2026").
function capitalize(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}

// Verde só para positivo, vermelho só para negativo: zero fica neutro.
function moneyTone(cents: number): string {
  return cents > 0 ? " is-income" : cents < 0 ? " text-error" : "";
}

function SummaryCards({ summary, onEditGoal }: { summary: FinanceSummary; onEditGoal: () => void }) {
  const {
    income_cents,
    expense_cents,
    invested_cents,
    balance_cents,
    previous_expense_cents,
    investment_goal_cents: goal,
  } = summary;
  // Variação dos gastos contra o mês anterior. Sem gasto no mês anterior, não
  // há base para porcentagem.
  const change =
    previous_expense_cents > 0
      ? Math.round(((expense_cents - previous_expense_cents) / previous_expense_cents) * 100)
      : null;
  const goalPercent = goal ? Math.min(100, Math.floor((Math.max(invested_cents, 0) / goal) * 100)) : 0;

  return (
    <div className="money-cards">
      <div className="money-card">
        <span className="money-card-label">Entradas</span>
        <span className={`money-card-value${income_cents > 0 ? " is-income" : ""}`}>{formatBRL(income_cents)}</span>
      </div>
      <div className="money-card">
        <span className="money-card-label">Gastos</span>
        <span className="money-card-value">{formatBRL(expense_cents)}</span>
        {change !== null && (
          <span className={`hint ${change > 0 ? "text-error" : "is-income"}`}>
            {change > 0 ? "+" : ""}
            {change}% vs. mês anterior
          </span>
        )}
      </div>
      {/* Investido fica fora dos gastos: é dinheiro guardado, não perdido. */}
      <button className="money-card money-card-button" onClick={onEditGoal}>
        <span className="money-card-label">Investido</span>
        <span className={`money-card-value${invested_cents > 0 ? " is-income" : ""}`}>
          {formatBRL(invested_cents)}
        </span>
        {goal ? (
          <>
            <div
              className="progress"
              role="progressbar"
              aria-valuenow={goalPercent}
              aria-valuemin={0}
              aria-valuemax={100}
              aria-label="Meta de investimento"
            >
              <div
                className={`progress-bar${goalPercent >= 100 ? " is-complete" : ""}`}
                style={{ width: `${goalPercent}%` }}
              />
            </div>
            <span className="hint">
              {goalPercent >= 100
                ? `meta de ${formatBRL(goal)} batida`
                : `faltam ${formatBRL(goal - Math.max(invested_cents, 0))} da meta`}
            </span>
          </>
        ) : (
          <span className="hint link-like">definir meta</span>
        )}
      </button>
      <div className="money-card">
        <span className="money-card-label">Sobra</span>
        <span className={`money-card-value${moneyTone(balance_cents)}`}>{formatBRL(balance_cents)}</span>
        <span className="hint">entradas − gastos − investido</span>
      </div>
    </div>
  );
}

function GoalForm({ goalCents, onSaved }: { goalCents: number | null; onSaved: () => void }) {
  const [amount, setAmount] = useState(goalCents ? centsToInput(goalCents) : "");
  const { saving, error, send } = useSubmit(onSaved);
  const cents = parseBRL(amount);

  function handleSubmit(event: FormEvent) {
    event.preventDefault();
    send("/finance/settings", "PATCH", { monthly_investment_goal_cents: cents });
  }

  return (
    <form className="form" onSubmit={handleSubmit}>
      {error && (
        <div className="alert" role="alert">
          {error}
        </div>
      )}
      <p className="hint">
        Quanto você quer investir por mês. Conta tudo que entrar na categoria Investimentos (aposentadoria,
        aportes).
      </p>
      <div className="field">
        <label htmlFor="goal-amount">Meta mensal (R$)</label>
        <input
          id="goal-amount"
          className="input"
          inputMode="decimal"
          autoFocus
          value={amount}
          onChange={(e) => setAmount(e.target.value)}
          placeholder="0,00"
        />
      </div>
      <div className="form-actions">
        {goalCents && (
          <button
            type="button"
            className="button button-ghost"
            disabled={saving}
            onClick={() => send("/finance/settings", "PATCH", { monthly_investment_goal_cents: null })}
          >
            Remover meta
          </button>
        )}
        <button className="button" type="submit" disabled={cents === null || saving}>
          {saving ? "Salvando…" : "Salvar"}
        </button>
      </div>
    </form>
  );
}

// Barras em CSS: um gráfico de categorias não precisa de biblioteca. Uma cor
// só (categoria já está escrita do lado); o traço marca o mês anterior.
function CategoryBars({ summary }: { summary: FinanceSummary }) {
  const rows = summary.by_category;
  if (rows.length === 0) return null;
  const max = Math.max(...rows.map((r) => Math.max(r.expense_cents, r.previous_cents)), 1);

  return (
    <section className="section">
      <h2>Gastos por categoria</h2>
      <ul className="bars">
        {rows.map((r) => (
          <li key={r.category} className="bar-row">
            <div className="bar-label">
              <span>{FINANCE_CATEGORY_LABEL[r.category]}</span>
              <span className="bar-value">{formatBRL(r.expense_cents)}</span>
            </div>
            <div className="bar-track">
              <div className="bar-fill" style={{ width: `${(Math.max(r.expense_cents, 0) / max) * 100}%` }} />
              {r.previous_cents > 0 && (
                <div
                  className="bar-previous"
                  style={{ left: `${(r.previous_cents / max) * 100}%` }}
                  title={`Mês anterior: ${formatBRL(r.previous_cents)}`}
                />
              )}
            </div>
            {r.previous_cents > 0 && (
              <span className="hint bar-hint">mês anterior: {formatBRL(r.previous_cents)}</span>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

function TransactionRow({
  transaction: t,
  account,
  onClick,
}: {
  transaction: Transaction;
  account: FinanceAccount | undefined;
  onClick: () => void;
}) {
  return (
    <button className={`row${t.is_transfer ? " row-muted" : ""}`} onClick={onClick}>
      <div className="row-main">
        <span className="row-title">{t.merchant ?? t.description}</span>
        <span className="row-meta hint">
          {formatDayMonth(t.date)} · {account?.name ?? "Conta"}
          <span className="tag tag-muted">{FINANCE_CATEGORY_LABEL[t.category]}</span>
          {t.is_transfer && <span className="tag tag-muted">transferência</span>}
          {t.installment_total && (
            <span className="tag">
              {t.installment_current}/{t.installment_total}
            </span>
          )}
          {t.is_subscription && <span className="tag">assinatura</span>}
          {t.is_fee && <span className="tag tag-warn">tarifa</span>}
        </span>
      </div>
      <span className={`amount${t.amount_cents > 0 ? " is-income" : ""}`}>
        {t.amount_cents > 0 ? "+" : ""}
        {formatBRL(t.amount_cents)}
      </span>
    </button>
  );
}

function AccountsSection({
  accounts,
  summary,
  onEdit,
}: {
  accounts: FinanceAccount[];
  summary: FinanceSummary;
  onEdit: (account: FinanceAccount | null) => void;
}) {
  const totals = new Map(summary.by_account.map((a) => [a.account_id, a]));
  return (
    <section className="section">
      <div className="section-header">
        <div>
          <h2>Contas</h2>
          <p className="hint">Valor ao lado: gasto da conta no mês.</p>
        </div>
        <button className="link-button" onClick={() => onEdit(null)}>
          <PlusIcon />
          Nova conta
        </button>
      </div>
      <ul className="list">
        {accounts.map((a) => (
          <li key={a.id}>
            <button className={`row${a.active ? "" : " row-muted"}`} onClick={() => onEdit(a)}>
              <div className="row-main">
                <span className="row-title">{a.name}</span>
                <span className="row-meta">
                  <span className="tag">{ACCOUNT_KIND_LABEL[a.kind]}</span>
                  <span className="tag tag-muted">{ACCOUNT_SCOPE_LABEL[a.scope]}</span>
                  {!a.active && <span className="tag tag-muted">arquivada</span>}
                </span>
              </div>
              <span className="amount">{formatBRL(totals.get(a.id)?.expense_cents ?? 0)}</span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

// --- Formulários --------------------------------------------------------------

type Direction = "gasto" | "entrada";

function TransactionForm({
  transaction,
  accounts,
  archivedAccount,
  defaultDate,
  onSaved,
}: {
  transaction: Transaction | null;
  accounts: FinanceAccount[];
  archivedAccount: FinanceAccount | undefined;
  defaultDate: string;
  onSaved: () => void;
}) {
  // A pessoa digita o valor sem sinal e escolhe gasto/entrada; o sinal
  // (convenção do banco: saída negativa) é aplicado só no envio.
  const [direction, setDirection] = useState<Direction>(
    transaction && transaction.amount_cents > 0 ? "entrada" : "gasto",
  );
  const [description, setDescription] = useState(transaction?.description ?? "");
  const [amount, setAmount] = useState(transaction ? centsToInput(transaction.amount_cents) : "");
  const [date, setDate] = useState(transaction?.date ?? defaultDate);
  const [accountId, setAccountId] = useState(transaction?.account_id ?? accounts[0]?.id ?? "");
  // Lançamento de conta arquivada: a conta continua aparecendo no select.
  const accountOptions =
    transaction && !accounts.some((a) => a.id === transaction.account_id) && archivedAccount
      ? [archivedAccount, ...accounts]
      : accounts;
  const [category, setCategory] = useState<FinanceCategory>(transaction?.category ?? "mercado");
  const [isTransfer, setIsTransfer] = useState(transaction?.is_transfer ?? false);
  const { saving, error, setError, send } = useSubmit(onSaved);

  const cents = parseBRL(amount);
  const valid = description.trim() && cents !== null && date && accountId;

  function changeDirection(next: Direction) {
    setDirection(next);
    // Categoria padrão do lado escolhido. Dá para trocar: um estorno é uma
    // "entrada" em categoria de gasto (ex.: compras), e desconta o gasto.
    if (!transaction) setCategory(next === "gasto" ? "mercado" : "salario");
  }

  function handleSubmit(event: FormEvent) {
    event.preventDefault();
    if (cents === null) {
      setError("Valor inválido");
      return;
    }
    const body = {
      account_id: accountId,
      date,
      description: description.trim(),
      amount_cents: direction === "gasto" ? -cents : cents,
      category,
      is_transfer: isTransfer,
    };
    if (!transaction) {
      send("/finance/transactions", "POST", body);
      return;
    }
    // Conta igual: não reenviar. Assim dá para corrigir um lançamento antigo
    // de uma conta já arquivada (a API recusa mover PARA conta arquivada).
    const { account_id, ...rest } = body;
    send(
      `/finance/transactions/${transaction.id}`,
      "PATCH",
      account_id === transaction.account_id ? rest : body,
    );
  }

  // Lado escolhido primeiro na lista; o outro continua disponível.
  const groups = [
    { label: "Gastos", items: EXPENSE_CATEGORIES },
    { label: "Entradas", items: INCOME_CATEGORIES },
  ];
  if (direction === "entrada") groups.reverse();

  return (
    <form className="form" onSubmit={handleSubmit}>
      {error && (
        <div className="alert" role="alert">
          {error}
        </div>
      )}

      <div className="segmented segmented-2" role="group" aria-label="Tipo">
        {(["gasto", "entrada"] as const).map((d) => (
          <button
            key={d}
            type="button"
            className="day-toggle"
            aria-pressed={direction === d}
            onClick={() => changeDirection(d)}
          >
            {d === "gasto" ? "Gasto" : "Entrada"}
          </button>
        ))}
      </div>

      <div className="field">
        <label htmlFor="tx-description">Descrição</label>
        <input
          id="tx-description"
          className="input"
          maxLength={200}
          autoFocus={!transaction}
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          placeholder="Ex.: Mercado da semana"
        />
      </div>

      <div className="form-row">
        <div className="field">
          <label htmlFor="tx-amount">Valor (R$)</label>
          <input
            id="tx-amount"
            className="input"
            inputMode="decimal"
            value={amount}
            onChange={(e) => setAmount(e.target.value)}
            placeholder="0,00"
          />
        </div>
        <div className="field">
          <label htmlFor="tx-date">Data</label>
          <input
            id="tx-date"
            type="date"
            className="input"
            value={date}
            onChange={(e) => setDate(e.target.value)}
          />
        </div>
      </div>

      <div className="form-row">
        <div className="field">
          <label htmlFor="tx-account">Conta</label>
          <select
            id="tx-account"
            className="input"
            value={accountId}
            onChange={(e) => setAccountId(e.target.value)}
          >
            {accountOptions.map((a) => (
              <option key={a.id} value={a.id}>
                {a.name} ({ACCOUNT_SCOPE_LABEL[a.scope]})
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="tx-category">Categoria</label>
          <select
            id="tx-category"
            className="input"
            value={category}
            onChange={(e) => setCategory(e.target.value as FinanceCategory)}
          >
            {groups.map((g) => (
              <optgroup key={g.label} label={g.label}>
                {Object.entries(g.items).map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </optgroup>
            ))}
            <option value="investimentos">Investimentos (aporte ou resgate)</option>
            <option value="outros">Outros</option>
          </select>
        </div>
      </div>

      <label className="toggle">
        <input type="checkbox" checked={isTransfer} onChange={(e) => setIsTransfer(e.target.checked)} />
        É transferência (pagamento de fatura, PJ → PF, entre contas): não conta como gasto nem entrada
      </label>

      <div className="form-actions">
        {transaction && (
          <button
            type="button"
            className="button button-ghost"
            disabled={saving}
            onClick={() => {
              if (window.confirm("Apagar este lançamento?")) {
                send(`/finance/transactions/${transaction.id}`, "DELETE");
              }
            }}
          >
            Apagar
          </button>
        )}
        <button className="button" type="submit" disabled={!valid || saving}>
          {saving ? "Salvando…" : "Salvar"}
        </button>
      </div>
    </form>
  );
}

function AccountForm({ account, onSaved }: { account: FinanceAccount | null; onSaved: () => void }) {
  const [name, setName] = useState(account?.name ?? "");
  const [kind, setKind] = useState<AccountKind>(account?.kind ?? "checking");
  const [scope, setScope] = useState<AccountScope>(account?.scope ?? "pf");
  const { saving, error, send } = useSubmit(onSaved);

  function handleSubmit(event: FormEvent) {
    event.preventDefault();
    // O tipo não muda depois de criado: um cartão não vira conta corrente.
    if (account) send(`/finance/accounts/${account.id}`, "PATCH", { name: name.trim(), scope });
    else send("/finance/accounts", "POST", { name: name.trim(), kind, scope });
  }

  return (
    <form className="form" onSubmit={handleSubmit}>
      {error && (
        <div className="alert" role="alert">
          {error}
        </div>
      )}

      <div className="field">
        <label htmlFor="account-name">Nome</label>
        <input
          id="account-name"
          className="input"
          maxLength={100}
          autoFocus={!account}
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="Ex.: Nubank PJ"
        />
      </div>

      {!account && (
        <fieldset className="field">
          <legend>Tipo</legend>
          <div className="segmented segmented-3">
            {(Object.keys(ACCOUNT_KIND_LABEL) as AccountKind[]).map((k) => (
              <button
                key={k}
                type="button"
                className="day-toggle"
                aria-pressed={kind === k}
                onClick={() => setKind(k)}
              >
                {ACCOUNT_KIND_LABEL[k]}
              </button>
            ))}
          </div>
        </fieldset>
      )}

      <fieldset className="field">
        <legend>Pessoa</legend>
        <div className="segmented segmented-2">
          {(Object.keys(ACCOUNT_SCOPE_LABEL) as AccountScope[]).map((s) => (
            <button
              key={s}
              type="button"
              className="day-toggle"
              aria-pressed={scope === s}
              onClick={() => setScope(s)}
            >
              {s === "pf" ? "Pessoa física" : "Pessoa jurídica"}
            </button>
          ))}
        </div>
      </fieldset>

      <div className="form-actions">
        {account && (
          <button
            type="button"
            className="button button-ghost"
            disabled={saving}
            onClick={() => send(`/finance/accounts/${account.id}`, "PATCH", { active: !account.active })}
          >
            {account.active ? "Arquivar" : "Reativar"}
          </button>
        )}
        <button className="button" type="submit" disabled={!name.trim() || saving}>
          {saving ? "Salvando…" : "Salvar"}
        </button>
      </div>
    </form>
  );
}
