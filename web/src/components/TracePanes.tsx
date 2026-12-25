import { useEffect, useMemo, useState } from "react";
import type { RunState } from "../runState";
import { Details } from "./Details";
import { FlowView } from "./FlowView";
import { Legend } from "./Legend";
import { Timeline } from "./Timeline";

interface Props {
  run: RunState;
  live: boolean; // running bars grow with the wall clock
}

/** Flow, Timeline and Details of one run. Until someone clicks a step, Details follows the newest step. */
export function TracePanes({ run, live }: Props) {
  const spans = useMemo(() => run.order.map((id) => run.spans[id]).filter(Boolean), [run.order, run.spans]);
  const [picked, setPicked] = useState<string | null>(null);
  const [clock, setClock] = useState(() => Date.now() / 1000);

  const running = spans.some((s) => s.end === null);
  useEffect(() => {
    if (!live || !running) return;
    const timer = window.setInterval(() => setClock(Date.now() / 1000), 200);
    return () => window.clearInterval(timer);
  }, [live, running]);

  useEffect(() => {
    if (!spans.length) setPicked(null);
  }, [spans.length]);

  const latestKnown = spans.length ? Math.max(...spans.map((s) => s.end ?? s.start)) : 0;
  const now = live && running ? Math.max(clock, latestKnown) : latestKnown;
  const newest = [...spans].reverse().find((s) => s.end === null && s.kind !== "run") ?? spans[spans.length - 1];
  const selectedId = picked && run.spans[picked] ? picked : (newest?.id ?? null);
  const t0 = spans.length ? Math.min(...spans.map((s) => s.start)) : 0;

  return (
    <section className="trace">
      <div className="trace-top">
        <div className="pane pane-flow">
          <header className="pane-head">
            <h2>Flow</h2>
            <Legend />
          </header>
          <FlowView spans={spans} selected={selectedId} onSelect={setPicked} />
        </div>
        <div className="pane pane-details">
          <header className="pane-head">
            <h2>Details</h2>
            {picked && (
              <button type="button" className="link small" onClick={() => setPicked(null)}>
                follow newest
              </button>
            )}
          </header>
          <div className="pane-body">
            <Details span={selectedId ? (run.spans[selectedId] ?? null) : null} t0={t0} />
          </div>
        </div>
      </div>
      <div className="pane pane-timeline">
        <header className="pane-head">
          <h2>Timeline</h2>
          <span className="muted small">{spans.length ? `${spans.length} steps` : ""}</span>
        </header>
        <div className="pane-body">
          <Timeline spans={spans} selected={selectedId} onSelect={setPicked} now={now} />
        </div>
      </div>
    </section>
  );
}
