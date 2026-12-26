import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError } from "../api";
import { ServerBanner } from "../components/ServerBanner";
import type { BuildState, FolderList, Project, ScanFile, ScanResult } from "../types";

const USE_LABEL: Record<string, string> = {
  both: "Database + passages",
  database: "Database only",
  chunks: "Passages only",
  skip: "Leave out",
};
const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** Turn a folder into a project: scan, choose what happens to each file, build. */
export function DataPage() {
  const [folders, setFolders] = useState<FolderList | null>(null);
  const [projects, setProjects] = useState<Project[]>([]);
  const [folder, setFolder] = useState("");
  const [name, setName] = useState("");
  const [scan, setScan] = useState<ScanResult | null>(null);
  const [files, setFiles] = useState<ScanFile[]>([]);
  const [build, setBuild] = useState<BuildState>({ status: "idle" });
  const [group, setGroup] = useState<{ name: string; datasets: string[] }>({ name: "", datasets: [] });
  const [confirming, setConfirming] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [offline, setOffline] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const [f, p, b] = await Promise.all([api.folders(), api.projects(), api.buildState()]);
      setFolders(f);
      setProjects(p);
      setBuild(b);
      setOffline(null);
    } catch (e) {
      if (e instanceof ApiError && e.offline) setOffline(e.message);
      else setError(message(e));
    }
  }, []);

  useEffect(() => void refresh(), [refresh]);

  const running = build.status === "running";
  useEffect(() => {
    if (!running) return;
    const timer = window.setInterval(() => {
      api
        .buildState()
        .then((state) => {
          setBuild(state);
          if (state.status !== "running") void refresh();
        })
        .catch((e: unknown) => setOffline(message(e)));
    }, 700);
    return () => window.clearInterval(timer);
  }, [running, refresh]);

  async function attempt(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }

  const doScan = (path: string) =>
    attempt(async () => {
      setFolder(path);
      setScan(null);
      const found = await api.scan(path);
      setScan(found);
      setFiles(found.files);
      setName(found.name);
    });

  const doBuild = () =>
    attempt(async () => {
      const choices = Object.fromEntries(files.map((f) => [f.label, { use: f.use, chunking: f.chunking }]));
      setBuild(await api.build(scan!.folder, name.trim(), choices));
    });

  const remove = (project: string) =>
    attempt(async () => {
      await api.deleteProject(project);
      setConfirming("");
      await refresh();
    });

  const saveGroup = () =>
    attempt(async () => {
      await api.saveWorkspace(group.name.trim(), group.datasets);
      setGroup({ name: "", datasets: [] });
      await refresh();
    });

  const change = (label: string, patch: Partial<ScanFile>) =>
    setFiles((all) => all.map((f) => (f.label === label ? { ...f, ...patch } : f)));

  const datasets = projects.filter((p) => p.kind === "dataset");
  const chosen = files.filter((f) => f.use !== "skip").length;

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>Data</h1>
          <p className="lede">Put your files in a folder under data/, scan it, and build. Your files are read, never changed.</p>
        </div>
      </header>
      {offline && <ServerBanner message={offline} />}
      {error && (
        <div className="callout error" role="alert">
          {error}
        </div>
      )}

      <section className="card pad data-card">
        <h2>1. Choose a folder</h2>
        <div className="folder-row">
          {folders?.folders.map((f) => (
            <button key={f.path} type="button" disabled={busy || running} onClick={() => void doScan(f.path)}>
              {f.name}
              {f.project ? <span className="muted small"> · built</span> : null}
            </button>
          ))}
        </div>
        <form
          className="folder-row"
          onSubmit={(e) => {
            e.preventDefault();
            void doScan(folder.trim());
          }}
        >
          <input
            value={folder}
            onChange={(e) => setFolder(e.target.value)}
            placeholder={folders ? `${folders.root}/my-project, or any other folder` : "Folder path"}
            aria-label="Folder path"
          />
          <button type="submit" className="primary" disabled={busy || running || !folder.trim()}>
            {busy && !scan ? "Scanning…" : "Scan"}
          </button>
        </form>
      </section>

      {scan && (
        <section className="card pad data-card">
          <h2>2. Choose what happens to each file</h2>
          <p className="muted small">
            The proposal suits most projects. Passages answer “what does it say”; the database answers “how many” and “how
            much”.
          </p>
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>File</th>
                  <th>Type</th>
                  <th>Rows</th>
                  <th>Use</th>
                  <th>Chunking</th>
                </tr>
              </thead>
              <tbody>
                {files.map((f) => (
                  <tr key={f.label} className={f.use === "skip" ? "muted" : ""}>
                    <td>
                      {f.label}
                      {f.note && f.use !== "skip" && f.use !== "database" ? <div className="small warn-text">{f.note}</div> : null}
                    </td>
                    <td>{f.format}</td>
                    <td className="num">{f.rows === null ? "" : f.rows.toLocaleString()}</td>
                    <td>
                      <select value={f.use} aria-label={`Use of ${f.label}`} onChange={(e) => change(f.label, { use: e.target.value })}>
                        {f.uses.map((u) => (
                          <option key={u} value={u}>
                            {USE_LABEL[u] ?? u}
                          </option>
                        ))}
                      </select>
                    </td>
                    <td>
                      {(f.use === "both" || f.use === "chunks") && (
                        <select
                          value={f.chunking.split("+")[0]}
                          aria-label={`Chunking of ${f.label}`}
                          onChange={(e) => change(f.label, { chunking: `${e.target.value}+metadata` })}
                        >
                          {folders?.strategies.map((s) => <option key={s}>{s}</option>)}
                        </select>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {scan.notes.length > 0 && (
            <details className="small">
              <summary>{scan.notes.length} left out</summary>
              <ul>
                {scan.notes.map((n) => (
                  <li key={n}>{n}</li>
                ))}
              </ul>
            </details>
          )}
          <div className="folder-row">
            <input value={name} onChange={(e) => setName(e.target.value)} aria-label="Project name" placeholder="Project name" />
            <button type="button" className="primary" disabled={busy || running || !chosen || !name.trim()} onClick={() => void doBuild()}>
              Build {chosen} file{chosen === 1 ? "" : "s"}
            </button>
          </div>
        </section>
      )}

      {build.status !== "idle" && (
        <section className="card pad data-card" aria-live="polite">
          <h2>
            {running ? "Building" : build.status === "done" ? "Ready:" : "Could not build"} {build.name}
          </h2>
          {running && (
            <>
              <progress value={build.fraction} max={1} />
              <p className="muted small">{build.message}</p>
            </>
          )}
          {build.error && <p className="error-text">{build.error}</p>}
          {build.status === "done" && (
            <>
              <ul className="small">
                {build.results?.map((r) => (
                  <li key={r.label} className={r.status === "failed" ? "error-text" : ""}>
                    {r.label}: {r.status}
                    {r.tables ? ` · ${r.tables} table${r.tables === 1 ? "" : "s"}` : ""}
                    {r.passages ? ` · ${r.passages.toLocaleString()} passage${r.passages === 1 ? "" : "s"}` : ""}
                    {r.detail ? ` · ${r.detail}` : ""}
                  </li>
                ))}
              </ul>
              <Link to={`/?project=${encodeURIComponent(build.name ?? "")}`} className="button primary">
                Ask {build.name}
              </Link>
            </>
          )}
        </section>
      )}

      <section className="card pad data-card">
        <h2>Your projects</h2>
        {!projects.length && !offline && <p className="muted">None yet. Choose a folder above; data/mas610 is a ready example.</p>}
        <ul className="project-list">
          {projects.map((p) => (
            <li key={p.name}>
              <div>
                {p.ready ? <Link to={`/?project=${encodeURIComponent(p.name)}`}>{p.name}</Link> : <strong>{p.name}</strong>}
                <div className="muted small">
                  {p.kind === "workspace" ? `Group of ${p.datasets.join(", ")}` : `${p.files} files · ${p.folder}`}
                </div>
                {p.issues.length > 0 && (
                  <div className="small warn-text">
                    Build again: {p.issues.slice(0, 3).join("; ")}
                    {p.issues.length > 3 ? ` and ${p.issues.length - 3} more` : ""}
                  </div>
                )}
              </div>
              <div className="folder-row">
                {p.folder && (
                  <button type="button" disabled={busy || running} onClick={() => void doScan(p.folder!)}>
                    Build again
                  </button>
                )}
                {confirming === p.name ? (
                  <>
                    <button type="button" className="danger" disabled={busy || running} onClick={() => void remove(p.name)}>
                      Delete {p.kind === "workspace" ? "group" : "indexes"}
                    </button>
                    <button type="button" onClick={() => setConfirming("")}>
                      Keep
                    </button>
                  </>
                ) : (
                  <button type="button" disabled={busy || running} onClick={() => setConfirming(p.name)}>
                    Delete
                  </button>
                )}
              </div>
            </li>
          ))}
        </ul>
        {datasets.length > 1 && (
          <details>
            <summary>Search several projects together</summary>
            <div className="folder-row">
              {datasets.map((d) => (
                <label key={d.name} className="control check">
                  <input
                    type="checkbox"
                    checked={group.datasets.includes(d.name)}
                    onChange={(e) =>
                      setGroup((g) => ({
                        ...g,
                        datasets: e.target.checked ? [...g.datasets, d.name] : g.datasets.filter((x) => x !== d.name),
                      }))
                    }
                  />
                  <span>{d.name}</span>
                </label>
              ))}
            </div>
            <div className="folder-row">
              <input
                value={group.name}
                onChange={(e) => setGroup((g) => ({ ...g, name: e.target.value }))}
                placeholder="Name of the group"
                aria-label="Name of the group"
              />
              <button type="button" disabled={busy || !group.name.trim() || !group.datasets.length} onClick={() => void saveGroup()}>
                Save group
              </button>
            </div>
          </details>
        )}
      </section>
    </div>
  );
}
