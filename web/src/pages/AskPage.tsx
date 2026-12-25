import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { ApiError, api, followRun } from "../api";
import { FALLBACK_OPTIONS, RetrievalPanel } from "../components/RetrievalPanel";
import { RunView } from "../components/RunView";
import { ServerBanner } from "../components/ServerBanner";
import { demoRecording, play } from "../playback";
import { emptyRun, runReducer } from "../runState";
import type { ModelList, RetrievalOptions, RetrievalSettings, RunEvent, Workspace } from "../types";

const SAMPLE_QUESTIONS = [
  "Which report has the most cells?",
  "What does cell B2_2_I!J9 report, and how is residency decided?",
  "When must MAS 610 returns be submitted?",
];

/** Only what the person changed: the server applies it on top of the workspace's profile. */
function changedSettings(value: RetrievalSettings, base: RetrievalSettings): Partial<RetrievalSettings> {
  return Object.fromEntries(
    (Object.keys(value) as (keyof RetrievalSettings)[]).filter((k) => value[k] !== base[k]).map((k) => [k, value[k]]),
  ) as Partial<RetrievalSettings>;
}

export function AskPage({ demo = false }: { demo?: boolean }) {
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [models, setModels] = useState<ModelList | null>(null);
  const [options, setOptions] = useState<RetrievalOptions>(FALLBACK_OPTIONS);
  const [offline, setOffline] = useState<string | null>(null);

  const [scope, setScope] = useState("");
  const [model, setModel] = useState("");
  const [agent, setAgent] = useState(false);
  const [approveMode, setApproveMode] = useState<"manual" | "auto">("manual");
  const [settings, setSettings] = useState<RetrievalSettings>(FALLBACK_OPTIONS.defaults);
  const [question, setQuestion] = useState("");

  const [run, dispatch] = useReducer(runReducer, emptyRun);
  const [runId, setRunId] = useState<string | null>(null);
  const [startError, setStartError] = useState("");
  const [approving, setApproving] = useState(false);
  const stop = useRef<(() => void) | null>(null);

  // ---- load pickers (skipped in demo mode) -------------------------------------------------------------
  useEffect(() => {
    if (demo) return;
    api
      .workspaces()
      .then((ws) => {
        setOffline(null);
        setWorkspaces(ws);
        const preferred = ws.find((w) => w.name.toLowerCase() === "mas610") ?? ws.find((w) => w.ready) ?? ws[0];
        setScope((s) => s || preferred?.name || "");
      })
      .catch((e: unknown) => setOffline(e instanceof ApiError ? e.message : String(e)));
  }, [demo]);

  // Each workspace starts from its own retrieval profile (e.g. MAS610: BM25 off, rarity weighting, synonyms).
  useEffect(() => {
    if (demo || !scope) return;
    api
      .retrieval(scope)
      .then((ret) => {
        setOptions(ret);
        setSettings(ret.defaults);
      })
      .catch(() => undefined);
  }, [demo, scope]);

  useEffect(() => {
    if (demo || !scope) return;
    api
      .models(scope)
      .then((m) => {
        setModels(m);
        setModel((current) => (m.models.some((x) => x.key === current) ? current : m.default));
      })
      .catch(() => setModels(null));
  }, [demo, scope]);

  useEffect(() => () => stop.current?.(), []);

  // ---- demo --------------------------------------------------------------------------------------------
  const startDemo = useCallback(() => {
    stop.current?.();
    const recording = demoRecording();
    setQuestion(recording.question);
    setScope(recording.scope);
    setModel(recording.model);
    setRunId("demo");
    dispatch({ type: "reset", status: "queued" });
    let evidence: string[] = [];
    stop.current = play(
      recording.events,
      (event: RunEvent) => {
        if (event.event === "checkpoint") evidence = event.evidence.map((e) => e.id);
        // The recorded person approves everything when the approval step closes.
        if (event.event === "span.end" && event.span.name === "checkpoint.approval") {
          dispatch({ type: "approved", ids: evidence });
        }
        dispatch({ type: "event", event });
      },
      { maxGap: 2.4 },
    );
  }, []);

  useEffect(() => {
    if (demo) startDemo();
    else {
      stop.current?.();
      dispatch({ type: "reset" });
      setRunId(null);
      setQuestion("");
    }
  }, [demo, startDemo]);

  // ---- live run ----------------------------------------------------------------------------------------
  const ask = async () => {
    if (demo) return startDemo();
    stop.current?.();
    setStartError("");
    dispatch({ type: "reset", status: "queued" });
    try {
      const { id } = await api.startRun({
        scope,
        question: question.trim(),
        model,
        limit: 6,
        agent,
        approve: approveMode,
        retrieval: changedSettings(settings, options.defaults),
      });
      setRunId(id);
      stop.current = followRun(
        id,
        (event) => dispatch({ type: "event", event }),
        (message) => dispatch({ type: "fail", message }),
      );
    } catch (e) {
      dispatch({ type: "reset" });
      if (e instanceof ApiError && e.offline) setOffline(e.message);
      else setStartError(e instanceof Error ? e.message : String(e));
    }
  };

  const generate = async (ids: string[]) => {
    if (!runId) return;
    setApproving(true);
    try {
      await api.approve(runId, ids);
      dispatch({ type: "approved", ids });
    } catch (e) {
      setStartError(e instanceof Error ? e.message : String(e));
    } finally {
      setApproving(false);
    }
  };

  const busy = run.status !== "idle" && !run.done;
  const selectedWs = workspaces.find((w) => w.name === scope);
  const canApprove = !demo && approveMode === "manual" && run.status === "awaiting_approval" && !!runId;

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>Ask</h1>
          <p className="lede">
            Ask a question and watch every step: how evidence is found, what you approve, and how the answer is
            checked.
          </p>
        </div>
        {demo ? (
          <Link className="button" to="/">
            Leave demo
          </Link>
        ) : (
          <Link className="button" to="/demo">
            Watch the demo
          </Link>
        )}
      </header>

      {demo && (
        <div className="callout info">
          <strong>Demo mode.</strong> A recorded MAS610 run replayed with its real rhythm: no server or models needed.
          Values are illustrative. The recorded reviewer approves all evidence after a short pause.
        </div>
      )}
      {!demo && offline && <ServerBanner message={offline} />}

      <section className="ask-form card">
        <div className="pickers">
          <label className="field">
            <span>Workspace</span>
            <select value={scope} onChange={(e) => setScope(e.target.value)} disabled={demo || busy}>
              {demo && <option value={scope}>{scope}</option>}
              {workspaces.map((w) => (
                <option key={`${w.kind}:${w.name}`} value={w.name} disabled={!w.ready}>
                  {w.name}
                  {w.kind === "dataset" ? " (dataset)" : ""}
                  {w.ready ? "" : " · not ready"}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Answer model</span>
            <select value={model} onChange={(e) => setModel(e.target.value)} disabled={demo || busy}>
              {demo && <option value={model}>Qwen3 8B (recorded)</option>}
              {models?.models.map((m) => (
                <option key={m.key} value={m.key} disabled={!m.ready}>
                  {m.name}
                  {m.online ? " · online" : ""}
                  {m.ready ? "" : " · not downloaded"}
                </option>
              ))}
            </select>
          </label>
          <label className="field field-inline" title={selectedWs?.agent ? `Lead agent: ${selectedWs.agent}` : "This workspace has no agent"}>
            <input type="checkbox" checked={agent} onChange={(e) => setAgent(e.target.checked)} disabled={demo || busy} />
            <span>
              Use agent
              {selectedWs?.agent ? <em className="muted"> · {selectedWs.agent}</em> : null}
            </span>
          </label>
          <div className="field">
            <span>Approval</span>
            <span className="segmented">
              {(["manual", "auto"] as const).map((m) => (
                <button
                  key={m}
                  type="button"
                  className={approveMode === m ? "is-on" : ""}
                  onClick={() => setApproveMode(m)}
                  disabled={demo || busy}
                  title={m === "manual" ? "Stop before generation so you can review the evidence" : "Use all evidence at once"}
                >
                  {m === "manual" ? "review evidence" : "automatic"}
                </button>
              ))}
            </span>
          </div>
        </div>

        <RetrievalPanel options={options} value={settings} onChange={setSettings} />

        <form
          className="question-row"
          onSubmit={(e) => {
            e.preventDefault();
            void ask();
          }}
        >
          <textarea
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="Ask about MAS Notice 610: a report, a cell, a rule…"
            rows={2}
            disabled={demo || busy}
            onKeyDown={(e) => {
              if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
                e.preventDefault();
                void ask();
              }
            }}
          />
          <button
            type="submit"
            className="primary"
            disabled={demo ? busy : busy || question.trim().length < 2 || !scope || !!offline}
          >
            {demo ? (busy ? "Playing…" : "Replay demo") : busy ? "Running…" : "Ask"}
          </button>
        </form>
        {!demo && !question && (
          <div className="samples">
            <span className="muted small">Try:</span>
            {SAMPLE_QUESTIONS.map((q) => (
              <button key={q} type="button" className="chip-button" onClick={() => setQuestion(q)}>
                {q}
              </button>
            ))}
          </div>
        )}
        {startError && <div className="callout error small">{startError}</div>}
      </section>

      {run.status !== "idle" && (
        <RunView
          run={run}
          live={!demo}
          canApprove={canApprove}
          onGenerate={(ids) => void generate(ids)}
          approving={approving}
          approvalNote={demo ? "Demo: the recorded reviewer approves all passages in a moment…" : "Approving automatically…"}
        />
      )}
    </div>
  );
}
