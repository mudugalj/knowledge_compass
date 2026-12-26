// Thin wrappers over the Flask endpoints (backend/app.py). Every call throws ApiError with a readable message.
import type {
  AskBody,
  BuildState,
  Doc,
  DocSummary,
  FolderList,
  ModelList,
  Project,
  RetrievalOptions,
  RunEvent,
  RunSummary,
  SavedRun,
  ScanResult,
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
  projects: () => request<Project[]>("/api/projects"),
  deleteProject: (name: string) => request<{ ok: boolean }>(`/api/projects/${encodeURIComponent(name)}`, { method: "DELETE" }),
  saveWorkspace: (name: string, datasets: string[]) => post<{ ok: boolean }>("/api/workspaces", { name, datasets }),
  folders: () => request<FolderList>("/api/folders"),
  scan: (folder: string) => post<ScanResult>("/api/scan", { folder }),
  build: (folder: string, name: string, choices: Record<string, { use: string; chunking: string }>) =>
    post<BuildState>("/api/build", { folder, name, choices }),
  buildState: () => request<BuildState>("/api/build"),
  models: (scope: string) => request<ModelList>(`/api/models?scope=${encodeURIComponent(scope)}`),
  retrieval: (scope = "") =>
    request<RetrievalOptions>(`/api/settings/retrieval${scope ? `?scope=${encodeURIComponent(scope)}` : ""}`),
  startRun: (body: AskBody) => post<{ id: string }>("/api/runs", body),
  approve: (id: string, evidenceIds: string[]) =>
    post<{ ok: boolean }>(`/api/runs/${encodeURIComponent(id)}/approve`, { evidence_ids: evidenceIds }),
  runs: () => request<RunSummary[]>("/api/runs"),
  run: (id: string) => request<SavedRun>(`/api/runs/${encodeURIComponent(id)}`),
  docs: () => request<DocSummary[]>("/api/docs"),
  doc: (name: string) => request<Doc>(`/api/docs/${encodeURIComponent(name)}`),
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
