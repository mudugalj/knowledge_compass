import { useDeferredValue, useEffect, useMemo, useState } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { Answer, Flags, matchCitation } from "../components/Answer";
import { EvidenceCards, evidenceAnchor } from "../components/EvidenceCards";
import { safeComponents } from "../components/safeMarkdown";
import { fmtMs, fmtTokens } from "../format";
import type { EvidenceCard } from "../types";
import { Assessment } from "./Assessment";
import { activity, thoughts } from "./thinking";
import type { Turn } from "./useChat";

interface Props {
  turn: Turn;
  canApprove: boolean;
  onApprove: (ids: string[]) => Promise<void>;
  onTrace: () => void;
  tracing: boolean; // this turn is shown in the trace drawer
}

const CITATION = /\[([^[\]\n]+?::[^[\]\n]+?)\]/g;

function citedIds(answer: string, evidence: EvidenceCard[]): Set<string> {
  const ids = new Set<string>();
  for (const m of answer.matchAll(CITATION)) {
    const card = matchCitation(m[1], evidence);
    if (card) ids.add(card.id);
  }
  return ids;
}

function Thinking({ turn, running }: { turn: Turn; running: boolean }) {
  const spans = useDeferredValue(useMemo(() => turn.run.order.map((id) => turn.run.spans[id]).filter(Boolean), [turn.run]));
  const steps = useMemo(() => thoughts(spans), [spans]);
  const [open, setOpen] = useState(true);
  // Open while it works, folded once the answer is in: the reader can always unfold it.
  useEffect(() => setOpen(running), [running]);
  if (!steps.length) return null;
  const total = spans.find((s) => s.kind === "run")?.ms ?? null;
  return (
    <details className="thinking" open={open} onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}>
      <summary>
        {running ? <span className="spinner" aria-hidden="true" /> : <span className="thinking-icon" aria-hidden="true">✦</span>}
        <span>{running ? activity(spans, turn.run.status) : `Thought through ${steps.length} steps`}</span>
        {!running && total !== null && <span className="muted small">· {fmtMs(total)}</span>}
      </summary>
      <ol className="thoughts">
        {steps.map((s) => (
          <li key={s.id} className={`thought th-${s.status}`}>
            <span className={`dot kind-${s.kind}`} aria-hidden="true" />
            <div className="thought-body">
              <div className="thought-title">
                {s.title}
                {s.ms !== null && s.status !== "running" && <span className="thought-ms">{fmtMs(s.ms)}</span>}
                {s.status === "error" && <span className="verdict tone-bad">failed</span>}
              </div>
              {s.detail && <div className="thought-detail">{s.detail}</div>}
              {s.code && (
                <details className="thought-code">
                  <summary>{s.code.label}</summary>
                  <pre className="code small-code">{s.code.text}</pre>
                </details>
              )}
            </div>
          </li>
        ))}
      </ol>
    </details>
  );
}

function Sources({ evidence, cited, highlighted, approved }: {
  evidence: EvidenceCard[];
  cited: Set<string>;
  highlighted: string | null;
  approved: string[] | null;
}) {
  const kept = approved ? new Set(approved) : null;
  const used = evidence.filter((e) => !kept || kept.has(e.id));
  // Cited passages first, in evidence order; then the rest the model saw.
  const ordered = [...used.filter((e) => cited.has(e.id)), ...used.filter((e) => !cited.has(e.id))];
  const [open, setOpen] = useState(false);
  useEffect(() => {
    if (highlighted) setOpen(true);
  }, [highlighted]);
  if (!used.length) return null;
  return (
    <details className="sources" open={open} onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}>
      <summary>
        Sources <span className="muted small">· {cited.size} cited of {used.length}</span>
      </summary>
      <ol className="source-list">
        {ordered.map((e) => (
          <li key={e.id} id={evidenceAnchor(e.id)} className={`source${highlighted === e.id ? " is-highlighted" : ""}`}>
            <details open={highlighted === e.id || undefined}>
              <summary>
                <span className="evidence-num">S{evidence.indexOf(e) + 1}</span>
                <span className={`chip kind-chip ev-${e.kind}`}>{e.kind}</span>
                <span className="source-loc" title={e.location}>
                  {e.location}
                </span>
                {cited.has(e.id) ? <span className="verdict tone-good">cited</span> : <span className="muted small">not cited</span>}
              </summary>
              {e.sql && <pre className="code small-code">{e.sql}</pre>}
              <div className="source-text prose">
                <Markdown remarkPlugins={[remarkGfm]} components={safeComponents}>{e.text}</Markdown>
              </div>
              <div className="muted small">
                {e.source}
                {e.page !== null && e.page !== "" ? ` · page ${e.page}` : ""}
              </div>
            </details>
          </li>
        ))}
      </ol>
    </details>
  );
}

function Review({ turn, onApprove }: { turn: Turn; onApprove: (ids: string[]) => Promise<void> }) {
  const [checked, setChecked] = useState(() => new Set(turn.run.evidence.map((e) => e.id)));
  const [sending, setSending] = useState(false);
  const toggle = (id: string) =>
    setChecked((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  return (
    <section className="review">
      <header className="review-head">
        <div>
          <strong>Review the evidence</strong>
          <p className="muted small">The model has not seen anything yet. Untick passages that should not be used.</p>
        </div>
        <div className="review-actions">
          <button type="button" className="link small" disabled={sending} onClick={() => void onApprove([])}>
            Cancel
          </button>
          <button
            type="button"
            className="primary"
            disabled={!checked.size || sending}
            onClick={() => {
              setSending(true);
              void onApprove([...checked]).finally(() => setSending(false));
            }}
          >
            {sending ? "Sending…" : `Answer from ${checked.size} passage${checked.size === 1 ? "" : "s"}`}
          </button>
        </div>
      </header>
      <EvidenceCards evidence={turn.run.evidence} checked={checked} editable approved={null} highlighted={null} onToggle={toggle} />
    </section>
  );
}

/** One exchange: the question, then the assistant's thinking, review step, answer, sources and assessment. */
export function Message({ turn, canApprove, onApprove, onTrace, tracing }: Props) {
  const { run } = turn;
  const [highlighted, setHighlighted] = useState<string | null>(null);
  const running = !run.done && !turn.startError;
  const answer = run.result?.answer ?? "";
  const cited = useMemo(() => citedIds(answer, run.evidence), [answer, run.evidence]);
  const passages = run.approved ? run.approved.length : run.evidence.length;
  const [copied, setCopied] = useState(false);

  const cite = (id: string) => {
    setHighlighted(id);
    window.setTimeout(() => document.getElementById(evidenceAnchor(id))?.scrollIntoView({ behavior: "smooth", block: "center" }), 60);
    window.setTimeout(() => setHighlighted((h) => (h === id ? null : h)), 2600);
  };

  return (
    <article className="exchange">
      <div className="bubble-user">
        <p>{turn.question}</p>
      </div>
      <div className="bubble-assistant">
        <div className="avatar" aria-hidden="true">
          <svg viewBox="0 0 32 32" width="18" height="18">
            <circle cx="16" cy="16" r="13.5" fill="none" stroke="currentColor" strokeWidth="2.5" />
            <path d="M16 6.5l3.6 9.5-3.6 9.5-3.6-9.5z" fill="currentColor" />
          </svg>
        </div>
        <div className="assistant-body">
          {run.standalone && (
            <p className="standalone muted small">
              Understood as: <em>{run.standalone}</em>
            </p>
          )}
          <Thinking turn={turn} running={running} />
          {canApprove && run.status === "awaiting_approval" && <Review key={run.evidence.map((e) => e.id).join()} turn={turn} onApprove={onApprove} />}
          {!canApprove && run.status === "awaiting_approval" && <p className="muted small">Waiting for approval…</p>}

          {answer && (
            <div className="answer-block">
              <Answer answer={answer} evidence={run.evidence} onCite={cite} />
              <Flags flags={run.result?.flags ?? []} />
            </div>
          )}
          {turn.startError && <div className="callout error small">{turn.startError}</div>}
          {run.error && <div className="callout error small">{run.error}</div>}
          {run.status === "cancelled" && <p className="muted small">Cancelled: no evidence was approved, so nothing was generated.</p>}
          {run.notes
            .filter((n) => !/judge/i.test(n) || !run.judgment)
            .map((n) => (
              <p key={n} className="note small">
                {n}
              </p>
            ))}

          {(answer || run.checkpoint) && !canApprove && (
            <Sources evidence={run.evidence} cited={cited} highlighted={highlighted} approved={run.approved} />
          )}
          <Assessment judgment={run.judgment} judging={run.judging} passages={passages} cited={cited.size} />

          {(run.done || turn.runId) && (
            <footer className="exchange-foot">
              {run.totals && (
                <span className="muted small">
                  {fmtMs(run.totals.model_ms)} model time · {fmtTokens(run.totals.tokens_in)} in / {fmtTokens(run.totals.tokens_out)} out
                  {run.totals.cost_usd ? ` · $${run.totals.cost_usd.toFixed(4)}` : ""}
                </span>
              )}
              <span className="foot-actions">
                {answer && (
                  <button
                    type="button"
                    className="link small"
                    onClick={() => {
                      void navigator.clipboard.writeText(answer).then(() => {
                        setCopied(true);
                        window.setTimeout(() => setCopied(false), 1500);
                      });
                    }}
                  >
                    {copied ? "Copied" : "Copy"}
                  </button>
                )}
                {turn.runId && (
                  <button type="button" className={`link small${tracing ? " is-on" : ""}`} onClick={onTrace}>
                    {tracing ? "Hide trace" : "Trace"}
                  </button>
                )}
              </span>
            </footer>
          )}
        </div>
      </div>
    </article>
  );
}
