import { Handle, Position, type Node, type NodeProps } from "@xyflow/react";
import { memo } from "react";
import { fmtMs, fmtTokens, num } from "../format";
import { isSkipped, spanSubject } from "../runState";
import type { Span } from "../types";

export type SpanNodeData = { span: Span; selected: boolean };
export type SpanFlowNode = Node<SpanNodeData, "span">;

function SpanNodeView({ data }: NodeProps<SpanFlowNode>) {
  const { span, selected } = data;
  const status = isSkipped(span) && span.status !== "error" ? "skipped" : span.status;
  const subject = spanSubject(span);
  const tokensIn = num(span.attrs.tokens_in);
  const tokensOut = num(span.attrs.tokens_out);
  return (
    <div
      className={`span-node kind-${span.kind} status-${status}${selected ? " is-selected" : ""}`}
      title={`${span.name}${subject ? ` · ${subject}` : ""} · ${span.kind} · ${status}`}
    >
      <Handle type="target" position={Position.Top} isConnectable={false} />
      <div className="span-node-name">
        {span.name}
        {subject && <span className="span-node-subject"> · {subject}</span>}
      </div>
      <div className="span-node-meta">
        <span className="span-node-kind">{span.kind}</span>
        <span>{status === "running" ? "running…" : status === "skipped" ? "skipped" : fmtMs(span.ms)}</span>
        {span.kind === "model" && tokensIn !== undefined && (
          <span className="span-node-tokens">
            {fmtTokens(tokensIn)}
            {tokensOut !== undefined ? ` → ${fmtTokens(tokensOut)}` : ""} tok
          </span>
        )}
      </div>
      <Handle type="source" position={Position.Bottom} isConnectable={false} />
    </div>
  );
}

export const SpanNode = memo(SpanNodeView);
