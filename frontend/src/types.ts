// Formatos das respostas da API (espelham os schemas do backend).
// Datas sem hora ("2026-11-20") chegam como string ISO.

export type TokenOut = {
  access_token: string;
  token_type: string;
};

export type Me = {
  id: string;
  email: string;
  display_name: string;
};

export type Task = {
  id: string;
  name: string;
  category: string | null;
  // 0 = segunda ... 6 = domingo
  weekdays: number[];
  starts_on: string;
  active: boolean;
  created_at: string;
};

export type Tier = "basica" | "media" | "boa" | "muito_boa";

export type Reward = {
  id: string;
  name: string;
  description: string | null;
  tier: Tier;
  active: boolean;
  created_at: string;
};

export type Occurrence = {
  task_id: string;
  task_name: string;
  category: string | null;
  done: boolean;
  completion_id: string | null;
};

export type Day = {
  day: string;
  items: Occurrence[];
};

export type Week = {
  start: string;
  end: string;
  total: number;
  done: number;
  percent: number;
  complete: boolean;
  closed: boolean;
  days: Day[];
};

export type Completion = {
  id: string;
  task_id: string;
  day: string;
  completed_at: string;
};

// "meta": vale de meta concluída no prazo.
export type Period = "semana" | "mes" | "semestre" | "ano" | "meta";

export type Grant = {
  id: string;
  period: Period;
  period_start: string;
  tier: Tier;
  goal_id: string | null;
  goal_name: string | null;
  granted_at: string;
  reward_id: string | null;
  redeemed_at: string | null;
};

export type WeekClose = {
  week_start: string;
  complete: boolean;
  closed_at: string;
  grants: Grant[];
};

export type GoalCategory =
  | "financeira"
  | "saude"
  | "educacao"
  | "profissional"
  | "pessoal"
  | "relacionamentos"
  | "lazer"
  | "outra";

export type Difficulty = "facil" | "media" | "dificil" | "muito_dificil";

export type Goal = {
  id: string;
  name: string;
  description: string | null;
  category: GoalCategory;
  difficulty: Difficulty;
  deadline: string;
  active: boolean;
  created_at: string;
  subtasks_total: number;
  subtasks_done: number;
  // 0 a 100, arredondado para baixo
  progress: number;
  completed: boolean;
  // Vale da meta: só existe se foi concluída no prazo.
  grant_id: string | null;
  grant_tier: Tier | null;
  grant_redeemed: boolean;
};

export type Subtask = {
  id: string;
  name: string;
  done: boolean;
  done_at: string | null;
  created_at: string;
};

export type GoalDetail = Goal & { subtasks: Subtask[] };

// Resposta das mudanças nos passos: a meta atualizada e o vale que acabou de
// sair, se a mudança concluiu a meta no prazo.
export type GoalChange = {
  goal: GoalDetail;
  new_grant: Grant | null;
};

// --- Finanças ---
// Valores em centavos (inteiro). Nos lançamentos: saída negativa, entrada
// positiva. No resumo: tudo positivo (o sinal já foi resolvido pela categoria).

export type AccountKind = "checking" | "credit_card" | "cash";
export type AccountScope = "pf" | "pj";

export type FinanceAccount = {
  id: string;
  name: string;
  kind: AccountKind;
  scope: AccountScope;
  active: boolean;
  created_at: string;
};

export type ExpenseCategory =
  | "moradia"
  | "mercado"
  | "restaurante_delivery"
  | "transporte"
  | "saude"
  | "educacao"
  | "lazer"
  | "compras"
  | "assinaturas"
  | "contas_casa"
  | "impostos_taxas"
  | "dividas";
export type IncomeCategory = "salario" | "receita_pj" | "rendimentos";
export type FinanceCategory = ExpenseCategory | IncomeCategory | "investimentos" | "outros";
// Conta fixa é sempre saída: renda não entra.
export type BillCategory = ExpenseCategory | "investimentos" | "outros";

export type Transaction = {
  id: string;
  account_id: string;
  date: string;
  description: string;
  amount_cents: number;
  category: FinanceCategory;
  is_transfer: boolean;
  // Pagamento de conta fixa (null nos demais).
  bill_id: string | null;
  imported: boolean;
  // Preenchidos pela importação.
  merchant: string | null;
  installment_current: number | null;
  installment_total: number | null;
  is_fee: boolean;
  is_subscription: boolean;
  created_at: string;
};

export type FinanceSummary = {
  month: string;
  scope: AccountScope | null;
  income_cents: number;
  expense_cents: number;
  invested_cents: number;
  // Sobra = entradas - gastos - investido.
  balance_cents: number;
  previous_expense_cents: number;
  investment_goal_cents: number | null;
  by_category: { category: FinanceCategory; expense_cents: number; previous_cents: number }[];
  by_account: { account_id: string; expense_cents: number; income_cents: number }[];
};

export type BillKind = "fixo" | "variavel";

export type Bill = {
  id: string;
  account_id: string;
  name: string;
  // Previsto, positivo.
  amount_cents: number;
  category: BillCategory;
  kind: BillKind;
  due_day: number;
  is_transfer: boolean;
  // "2026-12"
  starts_month: string;
  // Último mês (empréstimo/parcelamento). null: não termina.
  ends_month: string | null;
  active: boolean;
};

export type MonthBill = {
  bill: Bill;
  due_date: string;
  // Meses que faltam contando o atual (no último: 1). null: sem fim.
  remaining_months: number | null;
  payment: { transaction_id: string; amount_cents: number; date: string } | null;
};

export type FinanceSettings = {
  monthly_investment_goal_cents: number | null;
};

export type ProjectionMonth = {
  month: string;
  debt_cents: number;
  investment_cents: number;
  other_cents: number;
  // Parcelas de compras no cartão (das faturas importadas).
  installments_cents: number;
  // Empréstimos/parcelas pagos pela última vez neste mês.
  ending: string[];
};

// --- Importação ---

export type ImportCheck = { ok: boolean | null; message: string };

export type ImportRow = {
  date: string;
  description: string;
  merchant: string | null;
  amount_cents: number;
  category: FinanceCategory;
  confidence: number;
  category_source: "regra" | "heuristica" | "gemini" | null;
  is_transfer: boolean;
  is_fee: boolean;
  is_subscription: boolean;
  installment_current: number | null;
  installment_total: number | null;
  external_id: string | null;
  occurrence: number;
  duplicate: boolean;
  similar_to: string | null;
  bill_id: string | null;
  bill_name: string | null;
  bill_already_paid: boolean;
  selected: boolean;
};

export type ImportPreview = {
  account_id: string | null;
  external_account_id: string | null;
  source: "ofx" | "pdf";
  kind: "card" | "account";
  filename: string;
  file_sha256: string;
  period_start: string | null;
  period_end: string | null;
  statement_total_cents: number | null;
  details: Record<string, unknown>;
  checks: ImportCheck[];
  rows: ImportRow[];
};

export type ImportResult = {
  import_id: string;
  created: number;
  skipped_duplicates: number;
  bills_linked: number;
  rules_learned: number;
};
