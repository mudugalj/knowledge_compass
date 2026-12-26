import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { ApiError, api } from "../api";
import { MarkdownDoc } from "../components/MarkdownDoc";
import { ServerBanner } from "../components/ServerBanner";
import type { Doc, DocSummary } from "../types";

const base = (s: string) =>
  s
    .split("#")[0]
    .split("/")
    .pop()!
    .replace(/\.md$/i, "")
    .toLowerCase();

export function GuidePage() {
  const { name } = useParams();
  const navigate = useNavigate();
  const [docs, setDocs] = useState<DocSummary[] | null>(null);
  const [doc, setDoc] = useState<Doc | null>(null);
  const [offline, setOffline] = useState<string | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api
      .docs()
      .then(setDocs)
      .catch((e: unknown) => {
        setOffline(e instanceof ApiError ? e.message : String(e));
      });
  }, []);

  const current = name ?? (docs?.[0]?.name ?? "");
  useEffect(() => {
    if (!current) return;
    setError("");
    api
      .doc(current)
      .then((d) => {
        setDoc(d);
        window.scrollTo({ top: 0 });
      })
      .catch((e: unknown) => setError(e instanceof Error ? e.message : String(e)));
  }, [current]);

  // Links between these documents stay inside the app.
  const follow = (href: string) => {
    if (/^[a-z]+:/i.test(href) || href.startsWith("#")) return false;
    const target = docs?.find((d) => base(d.path ?? d.name) === base(href) || base(d.name) === base(href));
    if (!target) return false;
    navigate(`/guide/${encodeURIComponent(target.name)}`);
    return true;
  };

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>Guide</h1>
          <p className="lede">Start with the lab: it takes you from an empty folder to a measured project.</p>
        </div>
      </header>
      {offline && <ServerBanner message={offline} />}
      {error && <div className="callout warn">{error}</div>}
      <div className="design-layout">
        {docs && docs.length > 0 && (
          <nav className="doc-nav card">
            {docs.map((d) => (
              <button
                key={d.name}
                type="button"
                className={`doc-link${d.name === current ? " is-active" : ""}`}
                title={d.path}
                onClick={() => navigate(`/guide/${encodeURIComponent(d.name)}`)}
              >
                {d.title}
              </button>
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
