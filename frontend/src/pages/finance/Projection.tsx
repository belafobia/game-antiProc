import { parseISODate } from "../../lib/dates";
import { formatBRL } from "../../lib/money";
import type { ProjectionMonth } from "../../types";

const shortMonth = new Intl.DateTimeFormat("pt-BR", { month: "short", year: "2-digit" });

// Partes da barra empilhada. Cores fixas por significado (e legenda): dívida
// em laranja, parcelas do cartão em roxo, investimento em verde-água, o resto
// das contas fixas em azul.
const PARTS = [
  { key: "debt_cents", label: "Dívidas e empréstimos", color: "var(--syntax-orange)" },
  { key: "other_cents", label: "Outras contas fixas", color: "var(--accent)" },
  { key: "installments_cents", label: "Parcelas do cartão", color: "var(--syntax-purple)" },
  { key: "investment_cents", label: "Investimentos", color: "var(--syntax-teal)" },
] as const;

const total = (m: ProjectionMonth) =>
  m.debt_cents + m.other_cents + m.installments_cents + m.investment_cents;

// Quanto as contas fixas comprometem por mês. Mostra quando cada empréstimo
// acaba e quanto dinheiro isso libera.
export function Projection({ months }: { months: ProjectionMonth[] }) {
  const max = Math.max(...months.map(total), 1);
  if (months.every((m) => total(m) === 0)) return null;

  return (
    <section className="section">
      <div>
        <h2>Próximos meses</h2>
        <p className="hint">Quanto já está comprometido: contas fixas (valores previstos) e parcelas do cartão.</p>
      </div>

      <ul className="legend" aria-hidden>
        {PARTS.map((p) => (
          <li key={p.key}>
            <span className="legend-swatch" style={{ background: p.color }} />
            {p.label}
          </li>
        ))}
      </ul>

      <ul className="projection">
        {months.map((m, i) => {
          const freed = i > 0 ? total(months[i - 1]) - total(m) : 0;
          return (
            <li key={m.month} className="projection-row">
              <span className="projection-month">{shortMonth.format(parseISODate(`${m.month}-01`))}</span>
              <div
                className="projection-track"
                role="img"
                aria-label={PARTS.map((p) => `${p.label}: ${formatBRL(m[p.key])}`).join(", ")}
              >
                {PARTS.map((p) =>
                  m[p.key] > 0 ? (
                    <span
                      key={p.key}
                      className="projection-part"
                      style={{ width: `${(m[p.key] / max) * 100}%`, background: p.color }}
                      title={`${p.label}: ${formatBRL(m[p.key])}`}
                    />
                  ) : null,
                )}
              </div>
              <span className="amount projection-total">{formatBRL(total(m))}</span>
              {(m.ending.length > 0 || freed > 0) && (
                <span className="projection-note hint">
                  {m.ending.length > 0 && <>último mês: {m.ending.join(", ")}</>}
                  {m.ending.length > 0 && freed > 0 && " · "}
                  {freed > 0 && <span className="is-income">libera {formatBRL(freed)}</span>}
                </span>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
