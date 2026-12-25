import { fmtMs, fmtTokens } from "../format";
import type { Totals } from "../types";

export function TotalsStrip({ totals }: { totals: Totals | null }) {
  if (!totals) return null;
  const items: [string, string][] = [
    ["Tokens in", fmtTokens(totals.tokens_in)],
    ["Tokens out", fmtTokens(totals.tokens_out)],
    ["Model time", fmtMs(totals.model_ms)],
    ["Steps", String(totals.steps ?? "–")],
  ];
  if (totals.cost_usd) items.push(["Cost", `$${totals.cost_usd.toFixed(4)}`]);
  return (
    <div className="totals">
      {items.map(([label, value]) => (
        <div key={label} className="total">
          <span className="total-value">{value}</span>
          <span className="total-label">{label}</span>
        </div>
      ))}
    </div>
  );
}
