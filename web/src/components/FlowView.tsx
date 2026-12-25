import "@xyflow/react/dist/style.css";
import {
  Background,
  Controls,
  MarkerType,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
  type Edge,
  type NodeTypes,
} from "@xyflow/react";
import { useEffect, useMemo, useRef, useState } from "react";
import { buildEdges, layout, NODE_H, NODE_W } from "../flowLayout";
import { useTheme } from "../theme";
import type { Span } from "../types";
import { SpanNode, type SpanFlowNode } from "./SpanNode";

const nodeTypes: NodeTypes = { span: SpanNode };

interface Props {
  spans: Span[];
  selected: string | null;
  onSelect: (id: string) => void;
}

// Below this zoom the step names are too small to read. A run that does not fit at a readable zoom is shown at
// READABLE and scrolled instead: following the running step while it runs, from the top once it has finished.
const READABLE = 0.72;
const MAX_ZOOM = 1.1;
const PAD = 16;

function Graph({ spans, selected, onSelect, size }: Props & { size: { width: number; height: number } }) {
  const { theme } = useTheme();
  const { setViewport } = useReactFlow();
  const edges = useMemo(() => buildEdges(spans), [spans]);
  const positions = useMemo(() => layout(spans, edges), [spans, edges]);

  const nodes: SpanFlowNode[] = spans.map((span) => ({
    id: span.id,
    type: "span",
    position: positions.get(span.id) ?? { x: 0, y: 0 },
    data: { span, selected: span.id === selected },
    draggable: false,
    connectable: false,
  }));

  const flowEdges: Edge[] = edges.map((e) => {
    const target = spans.find((s) => s.id === e.target);
    return {
      id: e.id,
      source: e.source,
      target: e.target,
      animated: target?.status === "running",
      className: e.contains ? "edge-contains" : "edge-then",
      markerEnd: { type: MarkerType.ArrowClosed, width: 14, height: 14 },
    };
  });

  // Keep the run readable as nodes appear: fit it when it fits, otherwise scroll at a readable zoom.
  // Re-position only when a step appears or the running step changes, so a person's own panning is kept.
  const running = spans.find((sp) => sp.status === "running")?.id ?? null;
  const moment = `${spans.length}|${running ?? ""}`;
  useEffect(() => {
    if (!size.width || !size.height || !positions.size) return;
    const xs = [...positions.values()];
    const minX = Math.min(...xs.map((p) => p.x)), maxX = Math.max(...xs.map((p) => p.x)) + NODE_W;
    const minY = Math.min(...xs.map((p) => p.y)), maxY = Math.max(...xs.map((p) => p.y)) + NODE_H;
    const w = maxX - minX, h = maxY - minY;
    const fit = Math.min(MAX_ZOOM, (size.width - 2 * PAD) / w, (size.height - 2 * PAD) / h);
    const zoom = Math.max(fit, READABLE);
    const x = (size.width - w * zoom) / 2 - minX * zoom;
    let y = (size.height - h * zoom) / 2 - minY * zoom;
    if (h * zoom > size.height - 2 * PAD) {
      const focus = running ? positions.get(running) : null;
      y = focus  // keep the running step in the lower part of the view; else start at the top
        ? Math.min(PAD - minY * zoom, size.height - PAD - (focus.y + NODE_H) * zoom - size.height * 0.15)
        : PAD - minY * zoom;
    }
    const t = window.setTimeout(() => void setViewport({ x, y, zoom }, { duration: 250 }), 30);
    return () => window.clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- positions belong to this moment
  }, [moment, size.width, size.height, setViewport]);

  return (
    <ReactFlow
      nodes={nodes}
      edges={flowEdges}
      nodeTypes={nodeTypes}
      forceColorMode={theme}
      onNodeClick={(_, node) => onSelect(node.id)}
      nodesDraggable={false}
      nodesConnectable={false}
      elementsSelectable={false}
      minZoom={0.2}
      maxZoom={1.6}
      panOnScroll
      proOptions={{ hideAttribution: true }}
    >
      <Background gap={20} size={1} />
      <Controls showInteractive={false} position="bottom-right" />
    </ReactFlow>
  );
}

export function FlowView(props: Props) {
  if (!props.spans.length) {
    return <div className="pane-empty">Steps appear here as the question runs.</div>;
  }
  return <SizedFlow {...props} />;
}

function SizedFlow(props: Props) {
  const ref = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ width: 0, height: 0 });
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const observer = new ResizeObserver(([entry]) =>
      setSize({ width: entry.contentRect.width, height: entry.contentRect.height }));
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  return (
    <div className="flow-canvas" ref={ref}>
      <ReactFlowProvider>
        <Graph {...props} size={size} />
      </ReactFlowProvider>
    </div>
  );
}
