import type { Judgment } from "../types";

interface Props {
  judgment: Judgment | null;
  judging: boolean;
  passages: number; // approved passages the answer was written from
  cited: number; // distinct passages the answer cites
}

const VERDICT: Record<string, { label: string; tone: string }> = {
  supported: { label: "Supported", tone: "good" },
  partly_supported: { label: "Partly supported", tone: "warn" },
  unsupported: { label: "Unsupported", tone: "bad" },
};

const SUFFICIENT: Record<string, { label: string; tone: string; value: number }> = {
  yes: { label: "Sufficient", tone: "good", value: 1 },
  partly: { label: "Partly", tone: "warn", value: 0.5 },
  no: { label: "Not enough", tone: "bad", value: 0 },
};

const tone = (share: number) => (share >= 0.8 ? "good" : share >= 0.5 ? "warn" : "bad");

function Metric({ name, value, share, hint, reason, toneName }: {
  name: string;
  value: string;
  share: number;
  hint: string;
  reason?: string;
  toneName?: string;
}) {
  const t = toneName ?? tone(share);
  return (
    <details className={`metric tone-${t}`}>
      <summary title={hint}>
        <span className="metric-name">{name}</span>
        <span className="metric-value">{value}</span>
        <span className="metric-track" aria-hidden="true">
          <span className="metric-fill" style={{ width: `${Math.max(4, share * 100)}%` }} />
        </span>
      </summary>
      <p className="metric-hint">{hint}</p>
      {reason && <p className="metric-reason">{reason}</p>}
    </details>
  );
}

/** The judge's verdict as metric tiles: answer quality (1–5) and context quality (shares). Click a tile for why. */
export function Assessment({ judgment, judging, passages, cited }: Props) {
  if (judging && !judgment) {
    return (
      <section className="assessment is-pending" aria-live="polite">
        <span className="spinner" aria-hidden="true" /> The judge is checking the answer against the evidence…
      </section>
    );
  }
  if (!judgment) return null;
  const verdict = judgment.overall ? VERDICT[judgment.overall] : undefined;
  const ctx = judgment.context;
  const score = (key: "correctness" | "groundedness" | "citation_support") => judgment[key];
  const answerMetrics: [string, "correctness" | "groundedness" | "citation_support", string][] = [
    ["Accuracy", "correctness", "Does the answer address the question and read the facts, numbers and conditions correctly?"],
    ["Groundedness", "groundedness", "Is every claim supported by the approved evidence?"],
    ["Citation support", "citation_support", "Does each cited passage actually support the claim it is attached to?"],
  ];
  return (
    <section className="assessment" aria-label="Assessment">
      <header className="assessment-head">
        <span className="assessment-title">Assessment</span>
        {verdict && <span className={`verdict tone-${verdict.tone}`}>{verdict.label}</span>}
        {judgment.correction_required && <span className="verdict tone-warn">Needs correction</span>}
        {judgment.likely_issue && judgment.likely_issue !== "none" && (
          <span className="muted small">likely issue: {judgment.likely_issue}</span>
        )}
      </header>
      <div className="metrics">
        {answerMetrics.map(([name, key, hint]) => {
          const v = score(key);
          return typeof v === "number" ? (
            <Metric key={key} name={name} value={`${v}/5`} share={v / 5} hint={hint} reason={judgment.reasons?.[key]} />
          ) : null;
        })}
        {ctx && (
          <>
            <Metric
              name="Context precision"
              value={`${Math.round(ctx.precision * 100)}%`}
              share={ctx.precision}
              hint={`Share of retrieved passages that help answer the question: ${ctx.relevant.length} of ${passages}${ctx.first_relevant ? `; the first relevant one is #${ctx.first_relevant}` : ""}.`}
            />
            <Metric
              name="Context sufficiency"
              value={SUFFICIENT[ctx.sufficient]?.label ?? ctx.sufficient}
              share={SUFFICIENT[ctx.sufficient]?.value ?? 0}
              toneName={SUFFICIENT[ctx.sufficient]?.tone}
              hint="Do the relevant passages, together, contain everything needed to answer?"
              reason={ctx.reason}
            />
          </>
        )}
        {passages > 0 && (
          <Metric
            name="Evidence used"
            value={`${cited} of ${passages}`}
            share={cited / passages}
            hint="Approved passages the answer cites. Counted directly, not by the judge."
          />
        )}
      </div>
      {judgment.rationale && <p className="assessment-rationale">{judgment.rationale}</p>}
      {!!judgment.unsupported_claims?.length && (
        <details className="assessment-list">
          <summary>Unsupported claims ({judgment.unsupported_claims.length})</summary>
          <ul>
            {judgment.unsupported_claims.map((c) => (
              <li key={c}>{c}</li>
            ))}
          </ul>
        </details>
      )}
      {!!judgment.recommendations?.length && (
        <details className="assessment-list">
          <summary>Recommendations ({judgment.recommendations.length})</summary>
          <ul>
            {judgment.recommendations.map((c) => (
              <li key={c}>{c}</li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}
