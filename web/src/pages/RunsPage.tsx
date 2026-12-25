import { useEffect, useReducer, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ApiError, api } from "../api";
import { RunView } from "../components/RunView";
import { ServerBanner } from "../components/ServerBanner";
import { StatusPill } from "../components/StatusPill";
import { fmtDate, fmtMs, fmtTokens } from "../format";
import { play } from "../playback";
import { emptyRun, eventsFromSaved, runReducer } from "../runState";
import type { RunSummary, SavedRun } from "../types";

export function RunsPage() {
  const { id } = useParams();
  const [runs, setRuns] = useState<RunSummary[] | null>(null);
  const [offline, setOffline] = useState<string | null>(null);
  const [saved, setSaved] = useState<SavedRun | null>(null);
  const [loadError, setLoadError] = useState("");
  const [run, dispatch] = useReducer(runReducer, emptyRun);
  const [replaying, setReplaying] = useState(false);
  const stop = useRef<(() => void) | null>(null);

  useEffect(() => {
    api
      .runs()
      .then((r) => {
        setRuns(r);
        setOffline(null);
      })
      .catch((e: unknown) => setOffline(e instanceof ApiError ? e.message : String(e)));
  }, []);

  useEffect(() => {
    stop.current?.();
    setReplaying(false);
    setSaved(null);
    setLoadError("");
    if (!id) return dispatch({ type: "reset" });
    api
      .run(id)
      .then((r) => {
        setSaved(r);
        dispatch({ type: "load", run: r });
      })
      .catch((e: unknown) => setLoadError(e instanceof Error ? e.message : String(e)));
  }, [id]);

  useEffect(() => () => stop.current?.(), []);

  const replay = () => {
    if (!saved) return;
    stop.current?.();
    dispatch({ type: "reset", status: "queued" });
    dispatch({ type: "approved", ids: saved.approved ?? [] });
    setReplaying(true);
    const events = eventsFromSaved(saved);
    stop.current = play(events, (event) => {
      dispatch({ type: "event", event });
      if (event.event === "done") {
        setReplaying(false);
        dispatch({ type: "load", run: saved });
      }
    });
  };

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>Runs</h1>
          <p className="lede">Every question is saved with its steps, evidence and answer. Open one to review it.</p>
        </div>
      </header>
      {offline && <ServerBanner message={offline} />}

      <div className="runs-layout">
        <aside className="runs-list card">
          {runs === null && !offline && <p className="muted small pad">Loading…</p>}
          {runs?.length === 0 && (
            <p className="muted small pad">
              No saved runs yet. <Link to="/">Ask a question</Link> first.
            </p>
          )}
          {runs?.map((r) => (
            <Link key={r.id} to={`/runs/${r.id}`} className={`run-item${r.id === id ? " is-active" : ""}`}>
              <span className="run-q">{r.question}</span>
              <span className="run-meta">
                <StatusPill status={r.status} />
                <span>{r.scope}</span>
                <span>{fmtDate(r.created)}</span>
              </span>
              <span className="run-meta muted">
                {r.retrieval || "baseline"}
                {r.totals ? ` · ${fmtTokens(r.totals.tokens_in)} tok in · ${fmtMs(r.totals.model_ms)} model` : ""}
                {r.agent ? " · agent" : ""}
              </span>
            </Link>
          ))}
        </aside>

        <div className="runs-detail">
          {!id && <div className="pane-empty card">Choose a run on the left to see its flow, evidence and answer.</div>}
          {loadError && <div className="callout error">{loadError}</div>}
          {saved && (
            <>
              <div className="run-title card">
                <div>
                  <h2>{saved.question}</h2>
                  <p className="muted small">
                    {saved.scope} · {saved.model} · {saved.retrieval || "baseline"} · {fmtDate(saved.created)} · read-only
                  </p>
                </div>
                <button type="button" className="button" onClick={replay} disabled={replaying || !saved.spans?.length}>
                  {replaying ? "Replaying…" : "Replay"}
                </button>
              </div>
              <RunView run={run} live={false} canApprove={false} notes={saved.notes} />
            </>
          )}
        </div>
      </div>
    </div>
  );
}
