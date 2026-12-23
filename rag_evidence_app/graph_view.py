"""An interactive network view of a workspace. Plain JavaScript and SVG, no server, no downloads."""

import json

import streamlit as st

from rag_core.agent.graph import build

HEIGHT = 680
PAGE = """<!doctype html><meta charset="utf-8">
<style>
:root{--bg:#fff;--fg:#1d2433;--soft:#6b7385;--card:#fff;--line:#e2e6ee;--group:#f7f8fb}
body.dark{--bg:#1b222e;--fg:#e7ecf4;--soft:#9aa5b8;--card:#242c3a;--line:#3a4355;--group:#202836}
body{margin:0;font:12px -apple-system,"Segoe UI",sans-serif;background:var(--bg);color:var(--fg);display:flex;flex-direction:column;height:100vh}
#scroll{flex:1;overflow:auto}
#map{position:relative;padding:8px 22px}
svg{position:absolute;inset:0;pointer-events:none;overflow:visible;z-index:2}
path{fill:none;stroke:#e5484d;stroke-width:1.5;opacity:.75}
h4{margin:0 0 5px;font-size:10px;letter-spacing:.06em;text-transform:uppercase;color:var(--soft);font-weight:600}
.node{box-sizing:border-box;background:var(--card);border:1px solid var(--line);border-left:3px solid var(--c);border-radius:6px;padding:4px 8px;cursor:pointer;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.node.picked{outline:2px solid var(--c)} .dim{opacity:.25}
.agent{--c:#e5484d;font-weight:600;margin:0 auto;width:80%} .workspace{--c:#6e56cf;font-weight:600;text-align:center;width:60%;margin:0 auto}
.dataset{--c:#6e56cf;font-weight:600;margin-bottom:8px} .document{--c:#2f6feb} .table{--c:#12a594} .tag{--c:#f5a524} .tool{--c:#f08c8c}
.chips{display:flex;flex-wrap:wrap;gap:4px;justify-content:center;margin-top:4px}
.chips .node{border-left-width:1px;border-color:var(--c);border-radius:12px;padding:1px 8px;font-weight:400}
.down{text-align:center;color:var(--soft);line-height:18px;font-size:11px}
.group{background:var(--group);border:1px solid var(--line);border-radius:8px;padding:8px;margin-bottom:8px}
.cols{display:grid;grid-template-columns:1fr 1fr;gap:0 28px} .cols .node{margin-bottom:4px}
#info{border-top:1px solid var(--line);padding:6px 10px;height:104px;overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere}
</style>
<body class="__THEME__">
<div id="scroll"><div id="map"></div></div>
<div id="info">Click an item to see what it connects to.</div>
<script>
const data = __DATA__;
const map = document.getElementById("map"), info = document.getElementById("info"), NS = "http://www.w3.org/2000/svg";
const byId = {}, els = {};
data.nodes.forEach(n=>byId[n.id]=n);
const links = data.links.map(l=>({...l, a:byId[l.source], b:byId[l.target]}));
const of = kind => data.nodes.filter(n=>n.kind===kind);
const add = (parent, cls, text) => { const e=document.createElement("div"); e.className=cls||""; if(text) e.textContent=text; parent.appendChild(e); return e; };
let picked = null;
function card(n, parent){
  const e = add(parent, "node "+n.kind, n.label);
  e.title = n.label; els[n.id] = e;
  e.onclick = ev => { ev.stopPropagation(); select(picked===n?null:n); };
  return e;
}
const shownTools = new Set();
function agent(n){
  card(n, map);
  const chips = add(map, "chips");
  links.filter(l=>l.a===n && l.b.kind==="tool" && !shownTools.has(l.b.id)).forEach(l=>{ shownTools.add(l.b.id); card(l.b, chips); });
}
const invoked = new Set(links.filter(l=>l.label==="invokes").map(l=>l.b));
of("agent").filter(n=>!invoked.has(n)).forEach(agent);
of("agent").filter(n=>invoked.has(n)).forEach(n=>{ add(map,"down","↓ invokes"); agent(n); });
if (of("agent").length) add(map,"down","↓ works on");
const root = of("workspace")[0];
card(root, map);
add(map,"down","↓");
[root, ...of("dataset")].forEach(home=>{
  const held = kind => links.filter(l=>l.a===home && l.label==="holds" && l.b.kind===kind).map(l=>l.b)
    .sort((x,y)=>x.label.localeCompare(y.label));
  const docs = held("document"), tables = held("table");
  if (!docs.length && !tables.length) return;
  const group = add(map,"group");
  if (home!==root) card(home, group);
  const cols = add(group,"cols");
  [["Documents",docs],["Tables",tables]].forEach(([title,list])=>{
    const col = add(cols,"");
    if (list.length) add(col,"",title).outerHTML = "<h4>"+title+"</h4>";
    list.forEach(n=>card(n,col));
  });
});
const topics = of("tag").filter(n=>n.label.startsWith("Appendix")).sort((x,y)=>x.label.localeCompare(y.label));
const kinds = of("tag").filter(n=>!n.label.startsWith("Appendix")).sort((x,y)=>x.label.localeCompare(y.label));
[["Shared topics",topics],["Document types",kinds]].forEach(([title,list])=>{
  if (!list.length) return;
  const h = document.createElement("h4"); h.textContent = title; h.style.textAlign = "center"; h.style.marginTop = "6px"; map.appendChild(h);
  const chips = add(map,"chips"); list.forEach(n=>card(n,chips));
});
const svg = document.createElementNS(NS,"svg"); map.appendChild(svg);
function curve(x, y){
  const base = map.getBoundingClientRect(), a = x.getBoundingClientRect(), b = y.getBoundingClientRect();
  const ax=a.left-base.left, bx=b.left-base.left, ay=a.top-base.top+a.height/2, by=b.top-base.top+b.height/2;
  let d;
  if (ax+a.width < bx || bx+b.width < ax){  // side by side: join the facing edges
    const x1 = ax<bx ? ax+a.width : ax, x2 = ax<bx ? bx : bx+b.width, m=(x1+x2)/2;
    d = `M${x1} ${ay}C${m} ${ay} ${m} ${by} ${x2} ${by}`;
  } else {  // stacked: bow out through the margin so no card is crossed
    const right = ax+a.width/2 > base.width/2, x1 = right?ax+a.width:ax, x2 = right?bx+b.width:bx, m = right?Math.max(x1,x2)+18:Math.min(x1,x2)-18;
    d = `M${x1} ${ay}C${m} ${ay} ${m} ${by} ${x2} ${by}`;
  }
  const path = document.createElementNS(NS,"path"); path.setAttribute("d",d); svg.appendChild(path);
}
function select(n){
  picked = n; svg.replaceChildren();
  const mine = links.filter(l=>l.a===n||l.b===n), near = new Set(mine.flatMap(l=>[l.a,l.b]));
  Object.entries(els).forEach(([id,e])=>{ e.classList.toggle("picked", byId[id]===n); e.classList.toggle("dim", !!n && !near.has(byId[id])); });
  if (!n){ info.textContent = "Click an item to see what it connects to."; return; }
  mine.forEach(l=>{ const x=els[l.a.id], y=els[l.b.id]; if(x&&y) curve(x,y); });
  const lines = [n.label+"  ("+n.kind+")"];
  for (const [k,v] of Object.entries(n.details)) if (v!=="") lines.push(k+": "+v);
  mine.forEach(l=>lines.push((l.a===n?"→ "+l.b.label:"← "+l.a.label)+(l.label?"  ["+l.label+"]":"")));
  info.textContent = lines.join("\\n");
}
map.onclick = () => select(null);
window.onresize = () => select(picked);
</script>"""


def page(graph: dict, dark: bool = False) -> str:
    """File and column names are untrusted text: keep them from closing the script block."""
    return PAGE.replace("__THEME__", "dark" if dark else "light").replace("__DATA__", json.dumps(graph, ensure_ascii=False).replace("<", "\\u003c"))


def show_graph(title, collection, agent, assistants, scope):
    state = st.session_state
    key = (title, scope, repr((agent, assistants)))
    if state.get("graph", (None, None))[0] != key:
        with st.spinner("Mapping connections…"):
            collection.require_ready()  # document metadata is read from the loaded indexes
            state.graph = (key, build(title, collection, agent, assistants))
    with st.container(border=True, key="graph_panel"):
        st.markdown("**Connections**")
        st.iframe(page(state.graph[1], state.get("kb_dark", False)), height=HEIGHT)
        st.caption("Built from membership, table columns, document type and appendix references.")
