const LABELS: Record<string, string> = {
  idle: "Ready",
  queued: "Queued",
  retrieving: "Retrieving evidence",
  awaiting_approval: "Waiting for your approval",
  generating: "Generating the answer",
  done: "Done",
  error: "Error",
  cancelled: "Cancelled",
};

export function StatusPill({ status }: { status: string }) {
  return <span className={`status-pill st-${status}`}>{LABELS[status] ?? status}</span>;
}
