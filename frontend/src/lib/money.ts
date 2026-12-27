// Dinheiro trafega e é guardado em CENTAVOS inteiros (R$ 12,50 = 1250): float
// não representa centavos com exatidão (0.1 + 0.2 = 0.30000000000000004).
// A conversão para "R$ 12,50" acontece só aqui, na hora de mostrar/digitar.

const brl = new Intl.NumberFormat("pt-BR", { style: "currency", currency: "BRL" });

export function formatBRL(cents: number): string {
  // Dividir por 100 só para exibir é seguro: o valor não volta para conta.
  return brl.format(cents / 100);
}

// "12,50", "12.50", "1.234,56", "R$ 1.234" -> centavos (sempre positivo).
// null se não der para entender ou for zero.
export function parseBRL(input: string): number | null {
  let value = input.replace(/[^\d.,]/g, "");
  if (!value) return null;
  if (value.includes(",")) {
    // Formato brasileiro: ponto é milhar, vírgula é decimal.
    value = value.replace(/\./g, "").replace(",", ".");
  } else if (!/\.\d{1,2}$/.test(value)) {
    // Sem vírgula e sem "1 ou 2 dígitos no fim": os pontos são de milhar
    // ("1.234" = mil duzentos e trinta e quatro).
    value = value.replace(/\./g, "");
  }
  const number = Number(value);
  if (!Number.isFinite(number) || number <= 0) return null;
  // round: 12.345 vira 1235, em vez de 1234.4999...
  return Math.round(number * 100);
}

// Valor em centavos -> texto do campo do formulário ("12,50"), sem sinal.
export function centsToInput(cents: number): string {
  return (Math.abs(cents) / 100).toFixed(2).replace(".", ",");
}
