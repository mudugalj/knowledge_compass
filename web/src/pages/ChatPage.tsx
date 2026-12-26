import { Activity, useEffect, useMemo, useRef, useState } from "react";
import { useFormStatus } from "react-dom";
import { Link, useSearchParams } from "react-router-dom";
import { api, ApiError } from "../api";
import { FALLBACK_OPTIONS, RetrievalPanel } from "../components/RetrievalPanel";
import { ServerBanner } from "../components/ServerBanner";
import { TracePanes } from "../components/TracePanes";
import type { ModelList, ModelOption, Project, RetrievalOptions, RetrievalSettings } from "../types";
import { Message } from "../chat/Message";
import { forgetChat, loadChats, useChat, type ChatMeta } from "../chat/useChat";

const STARTERS: { title: string; question: string }[] = [
  { title: "Get an overview", question: "What are these documents about? List the main topics." },
  { title: "Find a rule", question: "What deadlines or time limits are mentioned?" },
  { title: "Count something", question: "How many rows does each table have?" },
  { title: "Look up a term", question: "Which terms are defined, and what do they mean?" },
];

const PREFS = "kc.chat.prefs.v1";
interface Prefs {
  project: string;
  model: string;
  judgeOn: boolean;
  judge: string;
  review: boolean;
}
const readPrefs = (): Partial<Prefs> => {
  try {
    return JSON.parse(localStorage.getItem(PREFS) ?? "{}") as Partial<Prefs>;
  } catch {
    return {};
  }
};

function preferredModel(list: ModelList, saved?: string): string {
  return saved && list.models.some((m) => m.key === saved && m.ready) ? saved : list.default;
}

function preferredJudge(list: ModelList, saved?: string): string {
  const judges = list.judges ?? [];
  if (saved && judges.some((m) => m.key === saved && m.ready)) return saved;
  const offline = judges.find((m) => !m.online && m.ready && m.key === list.judge_default) ?? judges.find((m) => !m.online && m.ready);
  return offline?.key ?? list.judge_default ?? "";
}

const label = (m: ModelOption) => `${m.name}${m.online && m.ready ? " · online" : ""}${m.ready ? "" : m.online ? " · not enabled" : " · not downloaded"}`;

function SendButton({ disabled }: { disabled: boolean }) {
  const { pending } = useFormStatus();
  return (
    <button type="submit" className="send" disabled={disabled || pending} aria-label="Send">
      {pending ? <span className="spinner" aria-hidden="true" /> : "↑"}
    </button>
  );
}

export function ChatPage() {
  const prefs = useMemo(readPrefs, []);
  const [offline, setOffline] = useState<string | null>(null);
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [params, setParams] = useSearchParams();
  const [scope, setScope] = useState(params.get("project") ?? prefs.project ?? "");
  const [models, setModels] = useState<ModelList | null>(null);
  const [model, setModel] = useState(prefs.model ?? "");
  const [judgeOn, setJudgeOn] = useState(prefs.judgeOn ?? false);
  const [judge, setJudge] = useState(prefs.judge ?? "");
  const [review, setReview] = useState(prefs.review ?? false);
  const [options, setOptions] = useState<RetrievalOptions>(FALLBACK_OPTIONS);
  const [settings, setSettings] = useState<RetrievalSettings>(FALLBACK_OPTIONS.defaults);
  const [draft, setDraft] = useState("");
  const [traceTurn, setTraceTurn] = useState<string | null>(null);
  const [recent, setRecent] = useState<ChatMeta[]>(() => loadChats().filter((c) => c.scope === scope));
  const { chat, ask, open, reset, approved } = useChat(scope);
  const thread = useRef<HTMLDivElement>(null);
  const stuck = useRef(true); // follow new content only while the reader is at the bottom

  // The projects on this machine, once. A remembered project that is gone falls back to the first ready one.
  useEffect(() => {
    api
      .projects()
      .then((list) => {
        setOffline(null);
        setProjects(list);
        const next = list.some((p) => p.name === scope) ? scope : (list.find((p) => p.ready)?.name ?? "");
        if (next !== scope) switchTo(next);
      })
      .catch((e: unknown) => setOffline(e instanceof ApiError ? e.message : String(e)));
    if (params.has("project")) setParams({}, { replace: true });
  }, []);

  // Each project starts from its own models and retrieval settings.
  useEffect(() => {
    let current = true;
    Promise.all([api.models(scope), api.retrieval(scope)])
      .then(([list, ret]) => {
        if (!current) return;
        setModels(list);
        setModel((m) => preferredModel(list, m));
        setJudge((j) => preferredJudge(list, j));
        setOptions(ret);
        setSettings(ret.defaults);
      })
      .catch((e: unknown) => current && setOffline(e instanceof ApiError ? e.message : String(e)));
    return () => {
      current = false;
    };
  }, [scope]);

  useEffect(() => {
    localStorage.setItem(PREFS, JSON.stringify({ project: scope, model, judgeOn, judge, review } satisfies Prefs));
  }, [scope, model, judgeOn, judge, review]);

  useEffect(() => {
    setRecent(loadChats().filter((c) => c.scope === scope));
  }, [chat.turns.length, chat.id, scope]);

  useEffect(() => {
    const el = thread.current;
    if (el && stuck.current) el.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
  }, [chat.turns]);

  // The judge scores an answer that is already shown: the next question may be sent meanwhile (it queues for the model).
  const busy = chat.turns.some((t) => !t.run.done && !t.startError && t.run.status !== "judging");
  const changed = Object.fromEntries(
    (Object.keys(settings) as (keyof RetrievalSettings)[]).filter((k) => settings[k] !== options.defaults[k]).map((k) => [k, settings[k]]),
  );
  const changedCount = Object.keys(changed).length;
  const traced = chat.turns.find((t) => t.id === traceTurn) ?? null;
  const project = projects?.find((p) => p.name === scope);
  const canSend = !busy && !offline && !!project?.ready && !!model && draft.trim().length >= 2;

  function switchTo(name: string) {
    setScope(name);
    reset(name);
    setTraceTurn(null);
  }

  async function send() {
    const question = draft.trim();
    if (question.length < 2 || busy) return;
    setDraft("");
    stuck.current = true;
    await ask(question, {
      model,
      limit: 6,
      approve: review ? "manual" : "auto",
      retrieval: changed,
      judge: judgeOn ? judge : "",
    });
  }

  const newChat = () => {
    reset(scope);
    setTraceTurn(null);
    setDraft("");
  };

  return (
    <div className={`chat-shell${traced ? " with-trace" : ""}`}>
      <aside className="chat-rail" aria-label="Chats">
        <button type="button" className="new-chat" onClick={newChat}>
          + New chat
        </button>
        <div className="rail-label">Recent</div>
        <ul className="rail-list">
          {recent.map((c) => (
            <li key={c.id} className={c.id === chat.id ? "is-current" : ""}>
              <button type="button" className="rail-item" onClick={() => open(c)} title={c.title}>
                {c.title}
                <span className="rail-meta">
                  {c.turns.length} turn{c.turns.length === 1 ? "" : "s"} · {new Date(c.created).toLocaleDateString()}
                </span>
              </button>
              <button
                type="button"
                className="rail-forget"
                aria-label={`Remove “${c.title}” from this list`}
                title="Remove from this list (saved runs stay on the server)"
                onClick={() => {
                  forgetChat(c.id);
                  setRecent(loadChats().filter((x) => x.scope === scope));
                }}
              >
                ×
              </button>
            </li>
          ))}
          {!recent.length && <li className="muted small rail-empty">Your chats appear here.</li>}
        </ul>
      </aside>

      <section className="chat-main">
        <header className="chat-bar">
          <div className="chat-title">
            <label className="control">
              <span>Project</span>
              <select value={scope} onChange={(e) => switchTo(e.target.value)} disabled={busy || !projects?.length}>
                {!projects?.length && <option value="">None yet</option>}
                {projects?.map((p) => (
                  <option key={p.name} value={p.name} disabled={!p.ready}>
                    {p.name}
                    {p.ready ? "" : " · build again"}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <div className="chat-controls">
            <label className="control">
              <span>Model</span>
              <select value={model} onChange={(e) => setModel(e.target.value)} disabled={busy}>
                {models?.models.map((m) => (
                  <option key={m.key} value={m.key} disabled={!m.ready}>
                    {label(m)}
                  </option>
                ))}
              </select>
            </label>
            <label className="control check" title="Score each answer for accuracy, groundedness, citations and context">
              <input type="checkbox" checked={judgeOn} onChange={(e) => setJudgeOn(e.target.checked)} disabled={busy} />
              <span>Judge</span>
            </label>
            {judgeOn && (
              <label className="control">
                <span className="sr-only">Judge model</span>
                <select value={judge} onChange={(e) => setJudge(e.target.value)} disabled={busy} aria-label="Judge model">
                  {models?.judges?.map((m) => (
                    <option key={m.key} value={m.key} disabled={!m.ready}>
                      {label(m)}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <label className="control check" title="Stop before the answer so you can untick passages">
              <input type="checkbox" checked={review} onChange={(e) => setReview(e.target.checked)} disabled={busy} />
              <span>Review evidence</span>
            </label>
            <details className="techniques">
              <summary>
                Techniques{changedCount ? <span className="badge">{changedCount}</span> : null}
              </summary>
              <div className="techniques-pop">
                <RetrievalPanel options={options} value={settings} onChange={setSettings} open />
              </div>
            </details>
          </div>
        </header>

        {offline && <ServerBanner message={offline} />}
        {projects && !project?.ready && !offline && (
          <div className="callout warn small">
            {projects.length ? "This project has new or changed files." : "There is no project to ask yet."}{" "}
            <Link to="/data">Build one on the Data page.</Link>
          </div>
        )}

        <div
          className="thread"
          ref={thread}
          onScroll={(e) => {
            const el = e.currentTarget;
            stuck.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
          }}
        >
          {!chat.turns.length ? (
            <div className="welcome">
              <h1>{scope ? `Ask ${scope}` : "Ask your documents"}</h1>
              <p className="muted">
                Every answer shows how it was found, cites its passages, and can be judged. Ask follow-ups: the chat
                remembers the conversation.
              </p>
              <div className="starters">
                {STARTERS.map((s) => (
                  <button key={s.title} type="button" className="starter" onClick={() => setDraft(s.question)}>
                    <strong>{s.title}</strong>
                    <span>{s.question}</span>
                  </button>
                ))}
              </div>
            </div>
          ) : (
            chat.turns.map((turn) => (
              <Message
                key={turn.id}
                turn={turn}
                canApprove={turn.run.status === "awaiting_approval"}
                tracing={traceTurn === turn.id}
                onTrace={() => setTraceTurn((t) => (t === turn.id ? null : turn.id))}
                onApprove={async (ids) => {
                  if (!turn.runId) return;
                  await api.approve(turn.runId, ids);
                  approved(turn.id, ids);
                }}
              />
            ))
          )}
        </div>

        <form className="composer" action={send}>
          <textarea
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            placeholder={chat.turns.length ? "Ask a follow-up…" : "Ask a question…"}
            aria-label="Message"
            rows={1}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault();
                if (canSend) e.currentTarget.form?.requestSubmit();
              }
            }}
          />
          <SendButton disabled={!canSend} />
        </form>
        <p className="composer-hint muted small">
          Enter to send · Shift+Enter for a new line{busy ? " · working…" : ""}
        </p>
      </section>

      <Activity mode={traced ? "visible" : "hidden"}>
        <aside className="trace-drawer" aria-label="Trace">
          <header className="drawer-head">
            <strong>Trace</strong>
            <span className="muted small drawer-q">{traced?.question}</span>
            <button type="button" className="link small" onClick={() => setTraceTurn(null)}>
              Close
            </button>
          </header>
          {traced && <TracePanes run={traced.run} live={!traced.run.done} />}
        </aside>
      </Activity>
    </div>
  );
}
