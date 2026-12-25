import { fmtMs } from "../format";
import { isSkipped, spanSubject } from "../runState";
import type { Span } from "../types";

interface Props {
  spans: Span[];
  selected: string | null;
  onSelect: (id: string) => void;
  now: number; // epoch seconds: where running bars end
}

/** Spans in tree order (parents before children, siblings by start), with their depth. */
function treeOrder(spans: Span[]): { span: Span; depth: number }[] {
  const ids = new Set(spans.map((s) => s.id));
  const children = new Map<string | null, Span[]>();
  for (const s of spans) {
    const key = s.parent && ids.has(s.parent) ? s.parent : null;
    children.set(key, [...(children.get(key) ?? []), s]);
  }
  const out: { span: Span; depth: number }[] = [];
  const walk = (parent: string | null, depth: number) => {
    for (const s of (children.get(parent) ?? []).sort((a, b) => a.start - b.start)) {
      out.push({ span: s, depth });
      walk(s.id, depth + 1);
    }
  };
  walk(null, 0);
  return out;
}

export function Timeline({ spans, selected, onSelect, now }: Props) {
  if (!spans.length) return <div className="pane-empty">A waterfall of steps, like a distributed trace.</div>;
  const t0 = Math.min(...spans.map((s) => s.start));
  const tEnd = Math.max(now, ...spans.map((s) => s.end ?? s.start));
  const total = Math.max(tEnd - t0, 0.001);
  const ticks = [0, 0.25, 0.5, 0.75, 1];

  return (
    <div className="timeline">
      <div className="timeline-axis">
        <div className="timeline-label-col" />
        <div className="timeline-track">
          {ticks.map((f) => (
            <span key={f} className="timeline-tick" style={{ left: `${f * 100}%` }}>
              {fmtMs(f * total * 1000)}
            </span>
          ))}
        </div>
      </div>
      {treeOrder(spans).map(({ span, depth }) => {
        const end = span.end ?? now;
        const left = ((span.start - t0) / total) * 100;
        const width = Math.max(((end - span.start) / total) * 100, 0.4);
        const status = isSkipped(span) && span.status !== "error" ? "skipped" : span.status;
        return (
          <button
            type="button"
            key={span.id}
            className={`timeline-row${span.id === selected ? " is-selected" : ""}`}
            onClick={() => onSelect(span.id)}
          >
            <div className="timeline-label-col" style={{ paddingLeft: 6 + depth * 12 }}>
              <span className={`dot kind-${span.kind}`} />
              <span className="timeline-name">
                {span.name}
                {spanSubject(span) && <span className="muted"> · {spanSubject(span)}</span>}
              </span>
            </div>
            <div className="timeline-track">
              <div
                className={`timeline-bar kind-${span.kind} status-${status}`}
                style={{ left: `${left}%`, width: `${width}%` }}
              />
              <span
                className="timeline-ms"
                style={left + width > 78 ? { right: `${100 - left + 0.8}%` } : { left: `${left + width + 0.8}%` }}
              >
                {span.end === null ? "…" : fmtMs(span.ms)}
              </span>
            </div>
          </button>
        );
      })}
    </div>
  );
}
