import { useEffect, useState } from "react";
import { ApiError, api } from "../api";
import { ServerBanner } from "../components/ServerBanner";
import { fmtMs } from "../format";
import type { Combination, ExperimentReport, ExperimentSummary } from "../types";

type Column = { key: string; label: string; higherIsBetter: boolean; get: (c: Combination) => number | undefined };

function columns(report: ExperimentReport): Column[] {
  return [
    ...report.k.map((k) => ({
      key: `r${k}`,
      label: `recall@${k}`,
      higherIsBetter: true,
      get: (c: Combination) => c[`recall@${k}`],
    })),
    { key: "mrr", label: "MRR", higherIsBetter: true, get: (c: Combination) => c.mrr },
    { key: "ms", label: "ms / question", higherIsBetter: false, get: (c: Combination) => c.ms },
  ];
}

function Delta({ value, base, higherIsBetter, isMs }: { value: number; base: number; higherIsBetter: boolean; isMs: boolean }) {
  const d = value - base;
  const noise = isMs ? Math.max(5, base * 0.1) : 0.0005;
  if (Math.abs(d) < noise) return <span className="delta same">±0</span>;
  const better = higherIsBetter ? d > 0 : d < 0;
  const sign = d > 0 ? "+" : "−";
  const text = isMs ? `${sign}${fmtMs(Math.abs(d))}` : `${sign}${Math.abs(d).toFixed(3)}`;
  return <span className={`delta ${better ? "better" : "worse"}`}>{text}</span>;
}

function missesOf(c: Combination, atFive: boolean): string[] {
  return (atFive ? c.misses_at_5 : c.misses) ?? c.misses ?? [];
}

export function ExperimentsPage() {
  const [list, setList] = useState<ExperimentSummary[] | null>(null);
  const [name, setName] = useState("");
  const [report, setReport] = useState<ExperimentReport | null>(null);
  const [offline, setOffline] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [atFive, setAtFive] = useState(true);

  useEffect(() => {
    api
      .experiments()
      .then((l) => {
        setList(l);
        setName((n) => n || l[0]?.name || "");
      })
      .catch((e: unknown) => setOffline(e instanceof ApiError ? e.message : String(e)));
  }, []);

  useEffect(() => {
    if (!name) return;
    setError("");
    api
      .experiment(name)
      .then(setReport)
      .catch((e: unknown) => setError(e instanceof Error ? e.message : String(e)));
  }, [name]);

  const cols = report ? columns(report) : [];
  const combos = report?.combinations ?? [];
  const baseline = combos.find((c) => c.label === "baseline") ?? combos[0];
  const best = new Map(
    cols.map((col) => {
      const values = combos.map(col.get).filter((v): v is number => typeof v === "number");
      return [col.key, col.higherIsBetter ? Math.max(...values) : Math.min(...values)];
    }),
  );
  const missK = atFive ? 5 : Math.max(...(report?.k ?? [8]));

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>Experiments</h1>
          <p className="lede">
            Each retrieval technique earns its place with a number. One row changes one thing from the baseline.
          </p>
        </div>
        {list && list.length > 0 && (
          <label className="field">
            <span>Report</span>
            <select value={name} onChange={(e) => setName(e.target.value)}>
              {list.map((x) => (
                <option key={x.name} value={x.name}>
                  {x.date} · {x.dataset} · {x.preset} ({x.scored} questions)
                </option>
              ))}
            </select>
          </label>
        )}
      </header>
      {offline && <ServerBanner message={offline} />}
      {list?.length === 0 && <div className="pane-empty card">No experiment reports yet.</div>}
      {error && <div className="callout error">{error}</div>}

      <div className="callout info legend-box">
        <p>
          <strong>recall@k</strong>: of the questions, the share whose expected sources are all among the first{" "}
          <em>k</em> passages retrieved. recall@1 asks "was the right passage first?", recall@8 "was it found at all?"
        </p>
        <p>
          <strong>MRR</strong> (mean reciprocal rank): how high the first right passage sits, on average. 1.0 means
          always first; 0.5 means typically second.
        </p>
        <p className="small muted">
          Colours compare each row with the baseline: <span className="delta better">green is better</span>,{" "}
          <span className="delta worse">red is worse</span>; the best value of each column is in bold.
          {report ? ` With ${report.scored} scored questions, one question moves recall by ${(1 / report.scored).toFixed(3)}.` : ""}
        </p>
      </div>

      {report && baseline && (
        <>
          <section className="section">
            <div className="table-wrap card">
              <table className="exp-table">
                <thead>
                  <tr>
                    <th>Combination</th>
                    {cols.map((c) => (
                      <th key={c.key} className="num">
                        {c.label}
                      </th>
                    ))}
                    <th className="num">misses@{missK}</th>
                  </tr>
                </thead>
                <tbody>
                  {combos.map((combo) => {
                    const isBase = combo === baseline;
                    return (
                      <tr key={combo.name} className={isBase ? "is-baseline" : ""}>
                        <td>
                          <div className="combo-name">{combo.name}</div>
                          <div className="muted small">{combo.label}</div>
                          {combo.error && <div className="error-text small">{combo.error}</div>}
                        </td>
                        {cols.map((col) => {
                          const v = col.get(combo);
                          const b = col.get(baseline);
                          return (
                            <td key={col.key} className={`num${v === best.get(col.key) ? " is-best" : ""}`}>
                              {typeof v === "number" ? (col.key === "ms" ? v.toFixed(1) : v.toFixed(3)) : "–"}
                              {!isBase && typeof v === "number" && typeof b === "number" && (
                                <Delta value={v} base={b} higherIsBetter={col.higherIsBetter} isMs={col.key === "ms"} />
                              )}
                            </td>
                          );
                        })}
                        <td className="num">{missesOf(combo, atFive).length}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </section>

          <section className="section">
            <header className="section-head">
              <div>
                <h2>Questions gained and lost</h2>
                <p className="muted small">Compared with the baseline: found now but missed before, and the reverse.</p>
              </div>
              <span className="segmented">
                <button type="button" className={atFive ? "is-on" : ""} onClick={() => setAtFive(true)}>
                  within top 5
                </button>
                <button type="button" className={atFive ? "" : "is-on"} onClick={() => setAtFive(false)}>
                  within top {Math.max(...report.k)}
                </button>
              </span>
            </header>
            <div className="gains">
              {combos
                .filter((c) => c !== baseline)
                .map((combo) => {
                  const baseMiss = new Set(missesOf(baseline, atFive));
                  const miss = new Set(missesOf(combo, atFive));
                  const gained = [...baseMiss].filter((q) => !miss.has(q));
                  const lost = [...miss].filter((q) => !baseMiss.has(q));
                  return (
                    <div key={combo.name} className="gain-card card">
                      <div className="combo-name">{combo.name}</div>
                      {!gained.length && !lost.length && <p className="muted small">Same questions as the baseline.</p>}
                      {gained.length > 0 && (
                        <p className="small">
                          <span className="delta better">gained</span> {gained.map((q) => <code key={q}>{q}</code>)}
                        </p>
                      )}
                      {lost.length > 0 && (
                        <p className="small">
                          <span className="delta worse">lost</span> {lost.map((q) => <code key={q}>{q}</code>)}
                        </p>
                      )}
                    </div>
                  );
                })}
            </div>
          </section>

          {report.not_scored.length > 0 && (
            <details className="section not-scored">
              <summary>
                {report.not_scored.length} questions not scored (answered from database tables, refusals, or no
                expected source)
              </summary>
              <ul>
                {report.not_scored.map((q) => (
                  <li key={q.id}>
                    <code>{q.id}</code> <span className="muted small">{q.reason}</span>
                  </li>
                ))}
              </ul>
            </details>
          )}
        </>
      )}
    </div>
  );
}
