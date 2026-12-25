import { useEffect, useState } from "react";
import type { RunState } from "../runState";
import { Answer, Flags } from "./Answer";
import { EvidenceCards, evidenceAnchor } from "./EvidenceCards";
import { StatusPill } from "./StatusPill";
import { TotalsStrip } from "./TotalsStrip";
import { TracePanes } from "./TracePanes";

interface Props {
  run: RunState;
  live: boolean;
  canApprove: boolean; // manual approval, live, and the run waits for a person
  onGenerate?: (ids: string[]) => void;
  approving?: boolean;
  approvalNote?: string;
  notes?: string[];
}

/** The whole picture of one run: trace panes, evidence checkpoint, answer, totals. */
export function RunView({ run, live, canApprove, onGenerate, approving, approvalNote, notes }: Props) {
  const [checked, setChecked] = useState<Set<string>>(new Set());
  const [highlighted, setHighlighted] = useState<string | null>(null);

  // Everything is ticked when the checkpoint arrives; people untick what should not be used.
  useEffect(() => {
    setChecked(new Set(run.evidence.map((e) => e.id)));
  }, [run.evidence]);

  const toggle = (id: string) =>
    setChecked((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const cite = (id: string) => {
    document.getElementById(evidenceAnchor(id))?.scrollIntoView({ behavior: "smooth", block: "center" });
    setHighlighted(id);
    window.setTimeout(() => setHighlighted((h) => (h === id ? null : h)), 2200);
  };

  const waiting = run.status === "awaiting_approval";
  return (
    <div className="run-view">
      <div className="run-status-line">
        <StatusPill status={run.status} />
        {run.error && <span className="error-text">{run.error}</span>}
      </div>
      {notes?.map((n) => (
        <div key={n} className="callout info small">
          {n}
        </div>
      ))}

      <TracePanes run={run} live={live} />

      {run.checkpoint && (
        <section className="section">
          <header className="section-head">
            <div>
              <h2>Evidence</h2>
              <p className="muted small">
                {canApprove
                  ? "Checkpoint: the model has not seen anything yet. Untick passages that should not be used, then generate."
                  : waiting
                    ? (approvalNote ?? "Waiting for approval.")
                    : `${run.approved ? run.approved.length : run.evidence.length} of ${run.evidence.length} passages were approved for the answer.`}
              </p>
            </div>
            {canApprove && (
              <button
                type="button"
                className="primary"
                disabled={!checked.size || approving}
                onClick={() => onGenerate?.([...checked])}
              >
                {approving ? "Sending…" : `Generate answer from ${checked.size}`}
              </button>
            )}
          </header>
          <EvidenceCards
            evidence={run.evidence}
            checked={checked}
            editable={canApprove}
            approved={run.approved}
            highlighted={highlighted}
            onToggle={toggle}
          />
        </section>
      )}

      {run.result && (
        <section className="section">
          <header className="section-head">
            <h2>Answer</h2>
          </header>
          <div className="answer-card">
            <Answer answer={run.result.answer} evidence={run.evidence} onCite={cite} />
            <Flags flags={run.result.flags} />
          </div>
        </section>
      )}

      <TotalsStrip totals={run.totals} />
    </div>
  );
}
