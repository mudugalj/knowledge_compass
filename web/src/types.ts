// Shapes of the API (backend/app.py, backend/runs.py, rag/tracing.py).

export type SpanKind = "run" | "stage" | "model" | "tool" | "check" | "store";
export type SpanStatus = "running" | "ok" | "error" | "skipped";

export type Attrs = Record<string, unknown>;

export interface Span {
  id: string;
  name: string;
  kind: SpanKind;
  parent: string | null;
  start: number; // epoch seconds
  end: number | null;
  ms: number | null;
  status: SpanStatus;
  attrs: Attrs;
  error: string;
}

export type EvidenceKind = "passage" | "sql" | "cell" | "table";

export interface EvidenceCard {
  id: string;
  location: string;
  source: string;
  page: number | string | null;
  kind: EvidenceKind;
  text: string;
  score: number | null;
  semantic: number | null;
  lexical: number | null;
  acronym: number | null;
  rerank: number | null;
  matched_query: string;
  sql: string;
  chunking: string;
}

export type RunStatus =
  | "queued"
  | "retrieving"
  | "awaiting_approval"
  | "generating"
  | "judging"
  | "done"
  | "error"
  | "cancelled";

export interface Totals {
  tokens_in?: number;
  tokens_out?: number;
  cost_usd?: number;
  model_ms?: number;
  steps?: number;
}

export interface RunSummary {
  id: string;
  scope: string;
  question: string;
  model: string;
  status: RunStatus;
  created: number;
  retrieval: string;
  totals: Totals | null;
  conversation?: string;
}

/** The judge's ratings, when a judge was chosen. Answer scores are 1–5; context precision is a share. */
export interface Judgment {
  overall?: "supported" | "partly_supported" | "unsupported";
  correctness?: number;
  groundedness?: number;
  citation_support?: number;
  correction_required?: boolean;
  likely_issue?: string;
  rationale?: string;
  reasons?: Partial<Record<"correctness" | "groundedness" | "citation_support", string>>;
  unsupported_claims?: string[];
  recommendations?: string[];
  context?: {
    relevant: number[];
    precision: number;
    first_relevant: number | null;
    sufficient: "yes" | "partly" | "no";
    reason: string;
  } | null;
}

export interface SavedRun extends RunSummary {
  limit?: number;
  approve?: "manual" | "auto";
  retrieval_settings?: Partial<RetrievalSettings>;
  evidence: EvidenceCard[];
  approved: string[] | null;
  answer: string;
  citations: string[];
  flags: string[];
  error: string;
  notes: string[];
  spans: Span[];
  judge?: string;
  judgment?: Judgment | null;
  standalone?: string;
  history_turns?: number;
}

interface Seq {
  seq: number;
}

export type RunEvent = Seq &
  (
    | { event: "span.start"; span: Span }
    | { event: "span.end"; span: Span }
    | { event: "status"; status: RunStatus }
    | { event: "checkpoint"; name: string; evidence: EvidenceCard[] }
    | { event: "result"; answer: string; citations: string[]; flags: string[]; status?: string }
    | { event: "judge"; model: string; judgment: Judgment | null }
    | { event: "error"; message: string }
    | { event: "done"; run: RunSummary }
  );

export interface RetrievalSettings {
  dense: boolean;
  lexical: number;
  acronym: number;
  metadata: number;
  rerank: string;
  diversify: boolean;
  supersede: boolean;
  decompose: string;
  rewrite: string;
  /** Acronym matches count by rarity in the dataset (BM25's IDF applied to acronyms). */
  acronym_idf: boolean;
  keep_codes: boolean;
  bm25_scope: string;
  /** Synonym groups from rag/profiles.json count as matches. */
  synonyms: boolean;
}

export interface RetrievalOptions {
  defaults: RetrievalSettings;
  /** "project profile" when rag/profiles.json has settings for the project, else "defaults". */
  source?: string;
  decompose: string[];
  rewrite: string[];
  reranker: string;
}

/** A built folder ("dataset") or a named group of them ("workspace"). */
export interface Project {
  name: string;
  kind: "workspace" | "dataset";
  datasets: string[];
  ready: boolean;
  issues: string[];
  folder?: string;
  files?: number;
}

export interface FolderList {
  root: string;
  strategies: string[];
  folders: { name: string; path: string; project: string }[];
}

export interface ScanFile {
  label: string;
  format: string;
  use: string;
  uses: string[];
  rows: number | null;
  chunking: string;
  note: string;
}

export interface ScanResult {
  folder: string;
  name: string;
  files: ScanFile[];
  notes: string[];
}

export interface BuildState {
  status: "idle" | "running" | "done" | "error";
  name?: string;
  message?: string;
  fraction?: number;
  error?: string;
  results?: { label: string; status: string; passages: number; tables: number; detail: string }[];
}

export interface ModelOption {
  key: string;
  name: string;
  ready: boolean;
  online: boolean;
}

export interface ModelList {
  default: string;
  models: ModelOption[];
  judge_default?: string;
  judges?: ModelOption[];
}

export interface AskBody {
  scope: string;
  question: string;
  model: string;
  limit: number;
  approve: "manual" | "auto";
  retrieval: Partial<RetrievalSettings>;
  /** A judge model key; leave empty for no judge. */
  judge?: string;
  conversation?: string;
  history?: { question: string; answer: string }[];
}

export interface DocSummary {
  name: string; // file stem, e.g. LAB
  title: string;
  path: string; // e.g. docs/LAB.md
}

export interface Doc extends DocSummary {
  markdown: string;
}
