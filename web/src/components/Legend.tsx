const KINDS: [string, string][] = [
  ["stage", "pipeline stage"],
  ["model", "model call"],
  ["tool", "tool"],
  ["store", "data store"],
  ["check", "check"],
];

export function Legend() {
  return (
    <div className="legend" aria-label="Colour key">
      {KINDS.map(([kind, label]) => (
        <span key={kind} className="legend-item" title={label}>
          <span className={`dot kind-${kind}`} />
          {kind}
        </span>
      ))}
      <span className="legend-sep" />
      <span className="legend-item" title="Running steps pulse">
        <span className="swatch status-running" />
        running
      </span>
      <span className="legend-item" title="Nothing to do for this question">
        <span className="swatch status-skipped" />
        skipped
      </span>
      <span className="legend-item" title="Failed">
        <span className="swatch status-error" />
        error
      </span>
    </div>
  );
}
