import { fmtMs } from "../format";
import { isSkipped } from "../runState";
import type { Span } from "../types";

const CODE_KEYS = new Set(["sql", "reply", "prompt", "query"]);

function looksLikeSql(text: string): boolean {
  return /^\s*(select|with|insert|update|delete)\b/i.test(text);
}

function Value({ name, value }: { name: string; value: unknown }) {
  if (typeof value === "string") {
    if (CODE_KEYS.has(name) && (value.includes("\n") || looksLikeSql(value))) {
      return <pre className="code">{value}</pre>;
    }
    return <span className="attr-text">{value || <em className="muted">empty</em>}</span>;
  }
  if (typeof value === "number") return <span className="attr-num">{value.toLocaleString()}</span>;
  if (typeof value === "boolean") return <span className={`attr-bool ${value ? "yes" : "no"}`}>{String(value)}</span>;
  if (value === null || value === undefined) return <em className="muted">none</em>;
  if (Array.isArray(value)) {
    if (!value.length) return <em className="muted">none</em>;
    if (value.every((v) => typeof v === "string" || typeof v === "number")) {
      return (
        <ul className="attr-list">
          {value.map((v, i) => (
            <li key={i}>{String(v)}</li>
          ))}
        </ul>
      );
    }
  }
  return <pre className="code">{JSON.stringify(value, null, 2)}</pre>;
}

export function Details({ span, t0 }: { span: Span | null; t0: number }) {
  if (!span) return <div className="pane-empty">Select a step in the flow or the timeline to see what it did.</div>;
  const status = isSkipped(span) && span.status !== "error" ? "skipped" : span.status;
  const attrs = Object.entries(span.attrs ?? {});
  return (
    <div className="details">
      <div className="details-head">
        <span className={`dot kind-${span.kind}`} />
        <h3>{span.name}</h3>
        <span className={`badge status-${status}`}>{status}</span>
      </div>
      <dl className="details-facts">
        <div>
          <dt>Kind</dt>
          <dd>{span.kind}</dd>
        </div>
        <div>
          <dt>Started</dt>
          <dd>+{fmtMs((span.start - t0) * 1000)}</dd>
        </div>
        <div>
          <dt>Took</dt>
          <dd>{span.end === null ? "running…" : fmtMs(span.ms)}</dd>
        </div>
      </dl>
      {span.error && (
        <div className="callout error">
          <strong>Error</strong>
          <pre className="code">{span.error}</pre>
        </div>
      )}
      {attrs.length ? (
        <table className="attrs">
          <tbody>
            {attrs.map(([key, value]) => (
              <tr key={key}>
                <th>{key}</th>
                <td>
                  <Value name={key} value={value} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <p className="muted small">No attributes recorded for this step.</p>
      )}
    </div>
  );
}
