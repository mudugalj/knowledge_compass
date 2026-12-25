// Turns a run's trace into the "Thinking" list a reader can follow: what the system decided and why, in words.
// Plumbing steps (opening the index, waiting for the model lock, embedding) stay in the trace drawer.
import { isSkipped } from "../runState";
import type { Span } from "../types";

export interface Thought {
  id: string;
  kind: Span["kind"];
  title: string;
  detail?: string;
  code?: { label: string; text: string };
  status: "running" | "done" | "skipped" | "error";
  ms: number | null;
}

const RETRIEVAL_WORDS: [RegExp, string][] = [
  [/\blexical=0\b/, "BM25 off"],
  [/\blexical=([\d.]+)/, "BM25 $1"],
  [/\+acronym_idf/, "rarity weighting"],
  [/\+synonyms/, "synonyms"],
  [/\+keep_codes/, "codes kept whole"],
  [/bm25_scope=dataset/, "dataset-wide BM25"],
  [/\brerank\b/, "re-ranking"],
  [/decompose=(\w+)/, "decompose ($1)"],
  [/rewrite=(\w+)/, "rewrite ($1)"],
  [/no dense/, "dense off"],
];

/** "lexical=0 · +acronym_idf · +synonyms" → "BM25 off, rarity weighting, synonyms". */
export function retrievalWords(label: string): string {
  if (!label || label === "baseline") return "the default mix";
  const parts = label.split(" · ").map((part) => {
    for (const [pattern, words] of RETRIEVAL_WORDS) if (pattern.test(part)) return part.replace(pattern, words);
    return part;
  });
  return parts.join(", ");
}

const str = (v: unknown) => (typeof v === "string" ? v : "");
const num = (v: unknown) => (typeof v === "number" ? v : undefined);
const list = (v: unknown) => (Array.isArray(v) ? v.map(String) : []);

function describe(span: Span, question: string): Omit<Thought, "id" | "kind" | "status" | "ms"> | null {
  const a = span.attrs ?? {};
  switch (true) {
    case span.name === "chat.rewrite":
      return a.changed
        ? { title: `Read the follow-up as “${str(a.standalone)}”`, detail: `Using the last ${num(a.turns) ?? 1} turn(s) of this chat.` }
        : { title: "The follow-up already stands on its own" };
    case span.name === "route": {
      const invoked = list(a.invoked);
      if (a.decision === "agent") {
        const lead = str(a.lead);
        const who = [lead, ...invoked].filter(Boolean);
        const kept = list(a.kept_from_conversation);
        const joined = invoked.filter((n) => !kept.includes(n));
        const why = [
          joined.length ? `${joined.join(", ")} joined because the question used one of their keywords.` : "",
          kept.length ? `${kept.join(", ")} stayed in from the question this follows.` : "",
        ].filter(Boolean).join(" ");
        return { title: `Routed to ${who.join(" + ") || "the workspace agent"}`, detail: why || undefined };
      }
      return { title: "No agent needed: searched the sources directly" };
    }
    case span.name === "retrieval.settings":
      return {
        title: `Retrieval: ${retrievalWords(str(a.applied))}`,
        detail: a.source === "dataset profile" ? "From this workspace's profile in retrieval_profiles.json." : "Chosen for this question.",
      };
    case span.name === "query.rewrite" || span.name === "query.decompose":
      return { title: span.name === "query.rewrite" ? "Reworded the search query" : "Split the question into parts" };
    case span.name === "agent.plan":
      return { title: `${str(a.agent) || "The agent"} planned its steps`, code: str(a.reply) ? { label: "Plan", text: str(a.reply) } : undefined };
    case span.name.startsWith("agent.tool."):
      // The input is shown only when the agent asked the tool something other than the question itself.
      return {
        title: `Used ${span.name.slice("agent.tool.".length).replace(/_/g, " ")}`,
        detail: str(a.input) && str(a.input).trim() !== question.trim() ? `Asked: ${str(a.input)}` : undefined,
      };
    case span.name === "agent.skip":
      return { title: `Skipped ${list(a.tools).map((n) => n.replace(/_/g, " ")).join(", ")}`, detail: str(a.reason) || undefined };
    case span.name.startsWith("knowledge."):
      return { title: `Knowledge layer: ${span.name.slice("knowledge.".length).replace(/_/g, " ")}` };
    case span.name === "cells.lookup":
      return isSkipped(span) ? null : { title: `Looked up the cell exactly${num(a.found) !== undefined ? ` (${a.found} found)` : ""}` };
    case span.name === "sql.write":
      return { title: "Wrote a database query", code: str(a.reply) ? { label: "Model reply", text: str(a.reply) } : undefined };
    case span.name === "sql.run":
      return {
        title: `Ran the query: ${num(a.rows) ?? 0} row(s)${a.truncated ? ", cut off at the limit" : ""}`,
        code: str(a.sql) ? { label: "SQL", text: str(a.sql) } : undefined,
      };
    case span.name === "retrieve.documents":
      return { title: `Searched ${num(a.sources) ?? "the"} document source(s)`, detail: num(a.passages) !== undefined ? `${a.passages} passages came back.` : undefined };
    case span.name === "rerank":
      return { title: "Re-ranked the candidates" };
    case span.name === "budget":
      return num(a.kept) !== undefined ? { title: `Kept the best ${a.kept} passage(s) for the answer` } : null;
    case span.name === "checkpoint.approval":
      return a.mode === "auto"
        ? { title: "Used all evidence (automatic approval)" }
        : span.end === null
          ? { title: "Waiting for you to review the evidence" }
          : { title: `You approved ${num(a.approved) ?? 0} of ${num(a.offered) ?? 0} passages` };
    case span.name === "generate": {
      const reasoning = str(a.reasoning);
      const tokens = num(a.tokens_in) !== undefined ? `${a.tokens_in} tokens in, ${num(a.tokens_out) ?? 0} out.` : undefined;
      return { title: `Wrote the answer${str(a.model) ? ` with ${str(a.model)}` : ""}`, detail: tokens, code: reasoning ? { label: "Model reasoning", text: reasoning } : undefined };
    }
    case span.name === "citations.map": {
      // Counts [S1]-style labels; a fine-tuned model writes file::location citations itself, so 0 is normal there.
      const unknown = list(a.unknown);
      if (!num(a.cited) && !unknown.length) return null;
      return { title: `Turned ${num(a.cited) ?? 0} source label(s) into exact locations`, detail: unknown.length ? `Not found among the passages: ${unknown.join(", ")}` : undefined };
    }
    case span.name === "check.ungrounded": {
      const flagged = list(a.flagged);
      return flagged.length
        ? { title: `Flagged ${flagged.length} value(s) not found in the evidence`, detail: flagged.join(", ") }
        : { title: "Every code and number in the answer appears in the evidence" };
    }
    case span.name === "judge.answer":
      return { title: "The judge scored the answer", detail: str(a.overall) ? `Verdict: ${str(a.overall).replace("_", " ")}.` : str(a.error) || undefined };
    case span.name === "judge.context":
      return { title: "The judge rated the passages", detail: num(a.precision) !== undefined ? `${Math.round((a.precision as number) * 100)}% relevant; sufficient: ${str(a.sufficient)}.` : str(a.error) || undefined };
    default:
      return null;
  }
}

export function thoughts(spans: Span[]): Thought[] {
  const out: Thought[] = [];
  const root = spans.find((s) => s.kind === "run");
  const standalone = spans.find((s) => s.name === "chat.rewrite" && s.attrs?.changed);
  const question = str(standalone?.attrs?.standalone) || str(root?.attrs?.question);
  const tools = new Set(spans.filter((s) => s.name.startsWith("agent.tool.")).map((s) => s.name.slice("agent.tool.".length)));
  for (const span of spans) {
    // A knowledge tool run by the agent is already listed as the agent's tool call.
    if (span.name.startsWith("knowledge.") && tools.has(span.name.slice("knowledge.".length))) continue;
    const said = describe(span, question);
    if (!said) continue;
    const status = span.end === null ? "running" : span.status === "error" ? "error" : isSkipped(span) ? "skipped" : "done";
    out.push({ id: span.id, kind: span.kind, status, ms: span.ms, ...said });
  }
  return out;
}

/** One short phrase for what the run is doing now, for the progress line. */
export function activity(spans: Span[], status: string): string {
  if (status === "queued") return "Queued";
  if (status === "awaiting_approval") return "Waiting for your review";
  if (status === "judging") return "Judging the answer";
  const running = [...spans].reverse().find((s) => s.end === null && s.kind !== "run");
  if (!running) return status === "generating" ? "Writing the answer" : "Working";
  if (running.name === "chat.rewrite") return "Reading the follow-up";
  if (running.name.startsWith("agent")) return "Agent working";
  if (running.name.startsWith("sql")) return "Querying the data";
  if (running.name === "generate") return "Writing the answer";
  if (running.name === "wait.model") return "Waiting for the model";
  if (running.name.startsWith("judge")) return "Judging the answer";
  return "Searching";
}
