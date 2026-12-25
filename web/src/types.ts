// Shapes of the FastAPI contract (server/runs.py, server/app.py, rag_core/tracing.py).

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

export type EvidenceKind = "passage" | "sql" | "cell" | "table" | "impact";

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
  agent: boolean;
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
  agent_steps: unknown[];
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
  /** Synonym groups from retrieval_profiles.json count as matches (MAS = the Authority). */
  synonyms: boolean;
}

export interface RetrievalOptions {
  defaults: RetrievalSettings;
  /** "dataset profile" when retrieval_profiles.json has settings for the workspace, else "defaults". */
  source?: string;
  decompose: string[];
  rewrite: string[];
  reranker: string;
}

export interface Workspace {
  name: string;
  kind: "workspace" | "dataset";
  datasets: string[];
  ready: boolean;
  missing: string[];
  agent: string;
  assistants: string[];
  sources?: number;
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
  /** Leave out: the question decides which agents take part. false forces plain retrieval. */
  agent?: boolean;
  approve: "manual" | "auto";
  retrieval: Partial<RetrievalSettings>;
  /** A judge model key; leave empty for no judge. */
  judge?: string;
  conversation?: string;
  history?: { question: string; answer: string }[];
}

export interface ExperimentSummary {
  name: string;
  dataset: string;
  preset: string;
  date: string;
  scored: number;
}

export interface PerQuestion {
  id: string;
  all_at: number | null;
  first_at: number | null;
  error: string;
  ms: number;
  top: string[];
}

export interface Combination {
  name: string;
  label: string;
  settings: Partial<RetrievalSettings>;
  mrr: number;
  ms: number;
  misses: string[];
  misses_at_5?: string[];
  per_question?: PerQuestion[];
  error?: string;
  [metric: `recall@${number}`]: number;
}

export interface ExperimentReport {
  dataset: string;
  questions: string;
  preset: string;
  date: string;
  k: number[];
  scored: number;
  not_scored: { id: string; reason: string }[];
  combinations: Combination[];
}

export interface DesignDocSummary {
  name: string; // file stem, e.g. MAS610_CELL_AGENT
  title: string;
  path?: string; // e.g. docs/MAS610_CELL_AGENT.md
  group?: string; // design | project | experiments
}

export interface DesignDoc extends DesignDocSummary {
  markdown: string;
}
