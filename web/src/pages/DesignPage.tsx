import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { ApiError, api } from "../api";
import { MarkdownDoc } from "../components/MarkdownDoc";
import { ServerBanner } from "../components/ServerBanner";
import type { DesignDoc, DesignDocSummary } from "../types";

const base = (s: string) =>
  s
    .split("#")[0]
    .split("/")
    .pop()!
    .replace(/\.md$/i, "")
    .toLowerCase();

function preferred(docs: DesignDocSummary[]): string {
  return (
    docs.find((d) => /cell_agent/i.test(d.name))?.name ?? docs.find((d) => /plan/i.test(d.name))?.name ?? docs[0]?.name ?? ""
  );
}

const GROUP_ORDER = ["design", "project", "experiments"];

function groups(docs: DesignDocSummary[]): [string, DesignDocSummary[]][] {
  const map = new Map<string, DesignDocSummary[]>();
  for (const d of docs) map.set(d.group ?? "documents", [...(map.get(d.group ?? "documents") ?? []), d]);
  return [...map.entries()].sort((a, b) => {
    const ia = GROUP_ORDER.indexOf(a[0]);
    const ib = GROUP_ORDER.indexOf(b[0]);
    return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
  });
}

export function DesignPage() {
  const { name } = useParams();
  const navigate = useNavigate();
  const [docs, setDocs] = useState<DesignDocSummary[] | null>(null);
  const [doc, setDoc] = useState<DesignDoc | null>(null);
  const [offline, setOffline] = useState<string | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api
      .designDocs()
      .then(setDocs)
      .catch((e: unknown) => {
        if (e instanceof ApiError && e.status === 404) setError("This API version has no design documents yet.");
        else setOffline(e instanceof ApiError ? e.message : String(e));
      });
  }, []);

  const current = name ?? (docs ? preferred(docs) : "");
  useEffect(() => {
    if (!current) return;
    setError("");
    api
      .designDoc(current)
      .then((d) => {
        setDoc(d);
        window.scrollTo({ top: 0 });
      })
      .catch((e: unknown) => setError(e instanceof Error ? e.message : String(e)));
  }, [current]);

  // Links between whitelisted docs (e.g. plan.md → docs/MAS610_CELL_AGENT.md) stay inside the app.
  const follow = (href: string) => {
    if (/^[a-z]+:/i.test(href) || href.startsWith("#")) return false;
    const target = docs?.find((d) => base(d.path ?? d.name) === base(href) || base(d.name) === base(href));
    if (!target) return false;
    navigate(`/design/${encodeURIComponent(target.name)}`);
    return true;
  };

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>Design</h1>
          <p className="lede">The thinking behind the assistant: the MAS610 base study, the plan, and how each part is measured.</p>
        </div>
      </header>
      {offline && <ServerBanner message={offline} />}
      {error && <div className="callout warn">{error}</div>}
      <div className="design-layout">
        {docs && docs.length > 0 && (
          <nav className="doc-nav card">
            {groups(docs).map(([group, items]) => (
              <div key={group} className="doc-group">
                <span className="doc-group-title">{group}</span>
                {items.map((d) => (
                  <button
                    key={d.name}
                    type="button"
                    className={`doc-link${d.name === current ? " is-active" : ""}`}
                    title={d.path ?? d.name}
                    onClick={() => navigate(`/design/${encodeURIComponent(d.name)}`)}
                  >
                    {d.title || d.name}
                  </button>
                ))}
              </div>
            ))}
          </nav>
        )}
        <article className="doc-body card">
          {doc ? <MarkdownDoc markdown={doc.markdown} onLink={follow} /> : !error && !offline && <p className="muted">Loading…</p>}
        </article>
      </div>
    </div>
  );
}
