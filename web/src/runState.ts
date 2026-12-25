// Folds the event stream of one run into what the panes show. Live runs, saved-run replays and the demo
// all feed the same reducer, so the three views behave identically.
import type { EvidenceCard, Judgment, RunEvent, RunStatus, SavedRun, Span, Totals } from "./types";

export interface RunResult {
  answer: string;
  citations: string[];
  flags: string[];
  status?: string;
}

export interface RunState {
  lastSeq: number;
  spans: Record<string, Span>;
  order: string[]; // span ids in start order
  status: RunStatus | "idle";
  evidence: EvidenceCard[];
  checkpoint: boolean; // the approval checkpoint has been reached
  approved: string[] | null;
  result: RunResult | null;
  error: string;
  totals: Totals | null;
  done: boolean;
  judgment: Judgment | null;
  judging: boolean; // a judge was asked for and has not reported yet
  notes: string[];
  standalone: string; // the follow-up rewritten to stand alone
}

export const emptyRun: RunState = {
  lastSeq: -1,
  spans: {},
  order: [],
  status: "idle",
  evidence: [],
  checkpoint: false,
  approved: null,
  result: null,
  error: "",
  totals: null,
  done: false,
  judgment: null,
  judging: false,
  notes: [],
  standalone: "",
};

export type RunAction =
  | { type: "reset"; status?: RunState["status"] }
  | { type: "event"; event: RunEvent }
  | { type: "approved"; ids: string[] }
  | { type: "fail"; message: string }
  | { type: "load"; run: SavedRun }
  | { type: "details"; run: SavedRun }; // what only the saved run carries: notes, judgment, rewrite

export function runReducer(state: RunState, action: RunAction): RunState {
  switch (action.type) {
    case "reset":
      return { ...emptyRun, status: action.status ?? "idle" };
    case "approved":
      return { ...state, approved: action.ids };
    case "fail":
      return { ...state, error: action.message, done: true };
    case "load":
      return fromSaved(action.run);
    case "details":
      return {
        ...state,
        notes: action.run.notes ?? [],
        judgment: action.run.judgment ?? state.judgment,
        judging: false,
        standalone: action.run.standalone ?? state.standalone,
      };
    case "event":
      return applyEvent(state, action.event);
  }
}

function applyEvent(state: RunState, event: RunEvent): RunState {
  if (event.seq <= state.lastSeq) return state; // reconnects resend old events
  const next: RunState = { ...state, lastSeq: event.seq };
  switch (event.event) {
    case "span.start":
    case "span.end": {
      const known = event.span.id in state.spans;
      next.spans = { ...state.spans, [event.span.id]: event.span };
      if (!known) next.order = [...state.order, event.span.id];
      if (event.span.name === "judge" && event.event === "span.start") next.judging = true;
      if (event.span.name === "chat.rewrite" && typeof event.span.attrs?.standalone === "string" && event.span.attrs.changed)
        next.standalone = event.span.attrs.standalone;
      return next;
    }
    case "status":
      next.status = event.status;
      return next;
    case "checkpoint":
      next.checkpoint = true;
      next.evidence = event.evidence;
      return next;
    case "result":
      next.result = { answer: event.answer, citations: event.citations, flags: event.flags, status: event.status };
      return next;
    case "judge":
      next.judgment = event.judgment;
      next.judging = false;
      return next;
    case "error":
      next.error = event.message;
      return next;
    case "done":
      next.done = true;
      next.status = event.run.status;
      next.totals = event.run.totals ?? null;
      return next;
  }
}

function fromSaved(run: SavedRun): RunState {
  const spans = [...(run.spans ?? [])].sort((a, b) => a.start - b.start);
  return {
    ...emptyRun,
    spans: Object.fromEntries(spans.map((s) => [s.id, s])),
    order: spans.map((s) => s.id),
    status: run.status,
    evidence: run.evidence ?? [],
    checkpoint: (run.evidence ?? []).length > 0,
    approved: run.approved,
    result: run.answer ? { answer: run.answer, citations: run.citations ?? [], flags: run.flags ?? [] } : null,
    error: run.error ?? "",
    totals: run.totals,
    done: true,
    judgment: run.judgment ?? null,
    notes: run.notes ?? [],
    standalone: run.standalone ?? "",
  };
}

/** A span that ran but had nothing to do: status skipped, or the `skipped` attribute set by the server. */
export function isSkipped(span: Span): boolean {
  return span.status === "skipped" || span.attrs?.skipped === true;
}

/** What a step is about, shown after its name: the source searched, the agent tool, the query number. */
export function spanSubject(span: Span): string {
  const a = span.attrs ?? {};
  const v = a.source ?? a.tool ?? a.agent ?? (typeof a.number === "number" ? `#${a.number}` : undefined);
  return typeof v === "string" || typeof v === "number" ? String(v) : "";
}

/** Turn a saved run back into a timed event stream, so a replay animates like the live run did. */
export function eventsFromSaved(run: SavedRun): { at: number; event: RunEvent }[] {
  const spans = [...(run.spans ?? [])].sort((a, b) => a.start - b.start);
  if (!spans.length) return [];
  const t0 = spans[0].start;
  const raw: { at: number; build: (seq: number) => RunEvent }[] = [];
  for (const span of spans) {
    const started: Span = { ...span, end: null, ms: null, status: "running" };
    raw.push({ at: span.start - t0, build: (seq) => ({ seq, event: "span.start", span: started }) });
    raw.push({ at: (span.end ?? span.start) - t0, build: (seq) => ({ seq, event: "span.end", span }) });
  }
  const approval = spans.find((s) => s.name === "checkpoint.approval");
  const checkpointAt = approval ? approval.start - t0 : 0;
  if (run.evidence?.length) {
    raw.push({
      at: checkpointAt,
      build: (seq) => ({ seq, event: "checkpoint", name: "evidence", evidence: run.evidence }),
    });
  }
  const last = Math.max(...spans.map((s) => (s.end ?? s.start) - t0));
  if (run.answer) {
    raw.push({
      at: last,
      build: (seq) => ({ seq, event: "result", answer: run.answer, citations: run.citations, flags: run.flags }),
    });
  }
  if (run.judgment) raw.push({ at: last, build: (seq) => ({ seq, event: "judge", model: run.judge ?? "", judgment: run.judgment ?? null }) });
  if (run.error) raw.push({ at: last, build: (seq) => ({ seq, event: "error", message: run.error }) });
  const { spans: _s, evidence: _e, ...summary } = run;
  raw.push({ at: last, build: (seq) => ({ seq, event: "done", run: summary }) });
  raw.sort((a, b) => a.at - b.at);
  return raw.map((r, i) => ({ at: r.at, event: r.build(i) }));
}
