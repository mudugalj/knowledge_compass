// Thin wrappers over the FastAPI endpoints. Every call throws ApiError with a readable message.
import type {
  AskBody,
  DesignDoc,
  DesignDocSummary,
  ExperimentReport,
  ExperimentSummary,
  ModelList,
  RetrievalOptions,
  RunEvent,
  RunSummary,
  SavedRun,
  Workspace,
} from "./types";

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number, // 0 = the server could not be reached
  ) {
    super(message);
  }
  get offline(): boolean {
    return this.status === 0 || this.status === 502 || this.status === 503 || this.status === 504;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, {
      ...init,
      headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    });
  } catch {
    throw new ApiError("The API server is not reachable.", 0);
  }
  const type = response.headers.get("content-type") ?? "";
  if (!response.ok) {
    let detail = response.statusText;
    if (type.includes("json")) {
      const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
      if (body?.detail) detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    }
    throw new ApiError(detail || `HTTP ${response.status}`, response.status);
  }
  if (!type.includes("json")) {
    // The Vite dev server answers unknown paths with index.html when the API is down.
    throw new ApiError("The API server is not reachable.", 0);
  }
  return (await response.json()) as T;
}

const post = <T>(path: string, body: unknown) => request<T>(path, { method: "POST", body: JSON.stringify(body) });

export const api = {
  health: () => request<{ ok: boolean; models_loaded: string[] }>("/api/health"),
  workspaces: () => request<Workspace[]>("/api/workspaces"),
  models: (scope: string) => request<ModelList>(`/api/models?scope=${encodeURIComponent(scope)}`),
  retrieval: (scope = "") =>
    request<RetrievalOptions>(`/api/settings/retrieval${scope ? `?scope=${encodeURIComponent(scope)}` : ""}`),
  startRun: (body: AskBody) => post<{ id: string }>("/api/runs", body),
  approve: (id: string, evidenceIds: string[]) =>
    post<{ ok: boolean }>(`/api/runs/${encodeURIComponent(id)}/approve`, { evidence_ids: evidenceIds }),
  runs: () => request<RunSummary[]>("/api/runs"),
  run: (id: string) => request<SavedRun>(`/api/runs/${encodeURIComponent(id)}`),
  experiments: () => request<ExperimentSummary[]>("/api/experiments"),
  experiment: (name: string) => request<ExperimentReport>(`/api/experiments/${encodeURIComponent(name)}`),
  designDocs: () => request<DesignDocSummary[]>("/api/design"),
  designDoc: (name: string) => request<DesignDoc>(`/api/design/${encodeURIComponent(name)}`),
};

/**
 * Follow a live run's server-sent events. Returns a function that stops listening.
 * EventSource reconnects on its own; the caller de-duplicates by `seq`.
 */
export function followRun(
  id: string,
  onEvent: (event: RunEvent) => void,
  onBroken: (message: string) => void,
): () => void {
  const source = new EventSource(`/api/runs/${encodeURIComponent(id)}/events`);
  let failures = 0;
  source.onmessage = (message) => {
    failures = 0;
    try {
      const event = JSON.parse(message.data as string) as RunEvent;
      onEvent(event);
      if (event.event === "done") source.close();
    } catch {
      /* ignore malformed lines */
    }
  };
  source.onerror = () => {
    failures += 1;
    if (failures >= 5 || source.readyState === EventSource.CLOSED) {
      source.close();
      onBroken("Lost the connection to the live event stream.");
    }
  };
  return () => source.close();
}
