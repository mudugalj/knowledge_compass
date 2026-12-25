# Knowledge Compass web app

React + TypeScript + Vite. It shows each step of a question while it runs: how evidence is found, what you
approve, and how the answer is checked. It talks to the FastAPI server in `../server` (spec.md, section 7).

## Run in development

```bash
cd web
npm install
npm run dev                      # http://localhost:5173, proxies /api to http://127.0.0.1:8010
```

In a second terminal, start the API from `work/`:

```bash
../../.venv-rag/bin/python -m server            # add --port 8765 if 8010 is taken (8000 is used by another app here)
```

If the API runs on another port, point the proxy at it: `KC_API=http://127.0.0.1:8765 npm run dev`.

You don't need the server or any models to see the app working: open **Demo** (`/demo`). It replays a recorded
MAS610 run.

## Build

```bash
npm run build        # type-checks (tsc --noEmit), then writes web/dist
npm run typecheck    # type-check only
```

When `web/dist` exists, `python -m server` serves it at http://127.0.0.1:8010. No Node is needed at run time.

## Pages

| Path | Page | What it does |
| --- | --- | --- |
| `/` | Chat | The MAS610 chat: follow-up questions, Thinking, Sources, the optional judge Assessment and a Trace drawer. MAS610 only; other workspaces use Streamlit. See [docs/MAS610_README.md](../docs/MAS610_README.md). |
| `/demo` | Demo | The step-by-step Ask view, replaying `src/fixtures/demo-run.json` with its recorded timing. The recorded reviewer approves the evidence after a short pause. |
| `/runs`, `/runs/:id` | Runs | Saved runs from `.rag/runs/`. Opening one shows the same panes, read-only; **Replay** animates the run again from its saved spans. |
| `/experiments` | Experiments | Pick a report from `docs/experiments/`. It shows recall@k, MRR and ms per combination, each compared with the baseline (green is better, red is worse, the best value in bold), and the questions gained and lost. |
| `/design`, `/design/:name` | Design | Whitelisted Markdown docs from `GET /api/design`, with GFM tables and Mermaid diagrams (theme follows light/dark; click a diagram to see it at full size). Opens `docs/MAS610_CELL_AGENT.md` by default. |

## How the Flow view maps spans to nodes

The server sends `span.start` and `span.end` events (`rag_core/tracing.py`). `src/runState.ts` builds the run
from these events. Live runs, saved-run replays and the demo all go through the same reducer.

- **One span = one node.** A node appears when its `span.start` arrives and updates on `span.end`.
- **Label:** the step name, the subject when there is one (the source a `search` looked in, for example), the
  time taken, and tokens in → out on `model` nodes.
- **Colour = kind:** stage (blue), model (violet), tool (amber), store (green), check (teal), run (slate).
- **Border = status:** a running step pulses, an error is red, and a skipped step is dashed grey. A step counts
  as skipped when `status` is `skipped` or the server set the attribute `skipped: true`.
- **Edges** (`src/flowLayout.ts`) show what had to finish before a step could start. Among the children of
  one parent, a step is linked from the sibling or siblings that ended before it started, so sequential steps
  form a chain and parallel steps fan out and back in. A step with no earlier sibling is linked from its parent
  by a dashed "contains" edge, so sub-steps branch off to the side of the main path.
- **Layout:** dagre, top to bottom, recalculated as nodes appear. The view refits to keep the whole run in sight.

**Timeline** draws the same spans as a waterfall: parents come before their children, each bar starts at the
span's start time, and its length is the duration. **Details** follows the newest step until you click a step
in either view. It shows every attribute, puts SQL in a code block, and shows any error text.

## Code map

```
src/
  api.ts            fetch wrappers + SSE follower (ApiError.offline drives the "server not running" banner)
  types.ts          the API contract
  runState.ts       event reducer; saved run → timed events for replay
  playback.ts       timed replay (demo fixture, saved runs)
  flowLayout.ts     spans → edges → dagre positions
  components/       FlowView, SpanNode, Timeline, Details, TracePanes, EvidenceCards, Answer, RetrievalPanel,
                    MarkdownDoc, Mermaid, TotalsStrip, ServerBanner, StatusPill, Legend, RunView
  pages/            AskPage, RunsPage, ExperimentsPage, DesignPage
  fixtures/         demo-run.json (recorded event stream; each event also has t = seconds since the start)
```
