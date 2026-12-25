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
import { useEffect, useMemo } from "react";
import { buildEdges, layout } from "../flowLayout";
import { useTheme } from "../theme";
import type { Span } from "../types";
import { SpanNode, type SpanFlowNode } from "./SpanNode";

const nodeTypes: NodeTypes = { span: SpanNode };

interface Props {
  spans: Span[];
  selected: string | null;
  onSelect: (id: string) => void;
}

function Graph({ spans, selected, onSelect }: Props) {
  const { theme } = useTheme();
  const { fitView } = useReactFlow();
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

  // Keep the whole run in view as nodes appear.
  const count = spans.length;
  useEffect(() => {
    const t = window.setTimeout(() => void fitView({ padding: 0.12, duration: 250, maxZoom: 1.1 }), 30);
    return () => window.clearTimeout(t);
  }, [count, fitView]);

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
      fitView
      minZoom={0.2}
      maxZoom={1.6}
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
  return (
    <div className="flow-canvas">
      <ReactFlowProvider>
        <Graph {...props} />
      </ReactFlowProvider>
    </div>
  );
}
