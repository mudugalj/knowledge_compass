// How spans become a graph.
//
// Every span is one node. Edges show "what had to finish before this step could start":
//   * among the children of one parent, a step is linked from the sibling(s) that ended before it started
//     and that nothing else in between depended on (sequential steps form a chain, parallel steps fan out
//     and back in);
//   * a step with no such sibling is linked from its parent ("contains"), so sub-steps branch off to the side.
// The root run node sits on top; dagre lays the graph out top to bottom.
import dagre from "@dagrejs/dagre";
import type { Span } from "./types";

export const NODE_W = 196;
export const NODE_H = 58;

export interface FlowEdge {
  id: string;
  source: string;
  target: string;
  contains: boolean; // parent → first child (dashed), rather than "then" (solid)
}

export function buildEdges(spans: Span[]): FlowEdge[] {
  const byParent = new Map<string, Span[]>();
  const ids = new Set(spans.map((s) => s.id));
  for (const span of spans) {
    if (!span.parent || !ids.has(span.parent)) continue;
    const list = byParent.get(span.parent) ?? [];
    list.push(span);
    byParent.set(span.parent, list);
  }
  const edges: FlowEdge[] = [];
  for (const [parent, children] of byParent) {
    children.sort((a, b) => a.start - b.start);
    for (const child of children) {
      const before = children.filter((s) => s !== child && s.end !== null && s.end <= child.start + 1e-6);
      // keep only the frontier: siblings not followed by another "before" sibling
      const frontier = before.filter(
        (s) => !before.some((t) => t !== s && s.end !== null && s.end <= t.start + 1e-6),
      );
      if (!frontier.length) {
        edges.push({ id: `${parent}>${child.id}`, source: parent, target: child.id, contains: true });
      } else {
        for (const s of frontier) edges.push({ id: `${s.id}>${child.id}`, source: s.id, target: child.id, contains: false });
      }
    }
  }
  return edges;
}

export function layout(spans: Span[], edges: FlowEdge[]): Map<string, { x: number; y: number }> {
  const g = new dagre.graphlib.Graph();
  g.setGraph({ rankdir: "TB", nodesep: 28, ranksep: 34, marginx: 16, marginy: 16 });
  g.setDefaultEdgeLabel(() => ({}));
  for (const span of spans) g.setNode(span.id, { width: NODE_W, height: NODE_H });
  for (const edge of edges) g.setEdge(edge.source, edge.target, { weight: edge.contains ? 1 : 3 });
  dagre.layout(g);
  const out = new Map<string, { x: number; y: number }>();
  for (const span of spans) {
    const n = g.node(span.id) as { x: number; y: number } | undefined;
    if (n) out.set(span.id, { x: n.x - NODE_W / 2, y: n.y - NODE_H / 2 });
  }
  return out;
}
