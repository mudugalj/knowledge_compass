import { Activity, useEffect, useMemo, useRef, useState } from "react";
import { useFormStatus } from "react-dom";
import { api, ApiError } from "../api";
import { FALLBACK_OPTIONS, RetrievalPanel } from "../components/RetrievalPanel";
import { ServerBanner } from "../components/ServerBanner";
import { TracePanes } from "../components/TracePanes";
import type { ModelList, ModelOption, RetrievalOptions, RetrievalSettings } from "../types";
import { Message } from "./Message";
import { forgetChat, loadChats, useChat, type ChatMeta } from "./useChat";

// The React app is the MAS610 workbench; other workspaces stay in the Streamlit app.
const SCOPE = "MAS610";

const STARTERS: { title: string; question: string }[] = [
  { title: "Explain a figure", question: "What makes up fixed deposits of resident natural persons, all currencies, in B2 Annex 2 Part I?" },
  { title: "Read a cell", question: "What does cell B2_2_I!J9 report, and how is residency decided?" },
  { title: "Deadlines", question: "When must MAS 610 returns be submitted?" },
  { title: "Structure", question: "Which report has the most cells?" },
];

const PREFS = "kc.chat.prefs.v1";
interface Prefs {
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

/** The fine-tuned MAS610 model when it is downloaded, else the server's default. */
function preferredModel(list: ModelList, saved?: string): string {
  const ready = list.models.filter((m) => m.ready);
  if (saved && ready.some((m) => m.key === saved)) return saved;
  const tuned = ready.filter((m) => !m.online && /mas610/i.test(m.key)).sort((a, b) => b.key.localeCompare(a.key));
  return tuned[0]?.key ?? list.default;
}

function preferredJudge(list: ModelList, saved?: string): string {
  const judges = list.judges ?? [];
  if (saved && judges.some((m) => m.key === saved && m.ready)) return saved;
  const offline = judges.find((m) => !m.online && m.ready && m.key === list.judge_default) ?? judges.find((m) => !m.online && m.ready);
  return offline?.key ?? list.judge_default ?? "";
}

const label = (m: ModelOption) => `${m.name}${/mas610/i.test(m.key) ? " · fine-tuned" : ""}${m.online ? " · online" : ""}${m.ready ? "" : " · not downloaded"}`;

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
  const [missing, setMissing] = useState(false);
  const [models, setModels] = useState<ModelList | null>(null);
  const [model, setModel] = useState(prefs.model ?? "");
  const [judgeOn, setJudgeOn] = useState(prefs.judgeOn ?? false);
  const [judge, setJudge] = useState(prefs.judge ?? "");
  const [review, setReview] = useState(prefs.review ?? false);
  const [options, setOptions] = useState<RetrievalOptions>(FALLBACK_OPTIONS);
  const [settings, setSettings] = useState<RetrievalSettings>(FALLBACK_OPTIONS.defaults);
  const [draft, setDraft] = useState("");
  const [traceTurn, setTraceTurn] = useState<string | null>(null);
  const [recent, setRecent] = useState<ChatMeta[]>(() => loadChats().filter((c) => c.scope === SCOPE));
  const { chat, ask, open, reset, approved } = useChat(SCOPE);
  const thread = useRef<HTMLDivElement>(null);
  const stuck = useRef(true); // follow new content only while the reader is at the bottom

  useEffect(() => {
    Promise.all([api.workspaces(), api.models(SCOPE), api.retrieval(SCOPE)])
      .then(([ws, list, ret]) => {
        setOffline(null);
        setMissing(!ws.some((w) => w.name.toLowerCase() === SCOPE.toLowerCase() && w.ready));
        setModels(list);
        setModel((m) => preferredModel(list, m));
        setJudge((j) => preferredJudge(list, j));
        setOptions(ret);
        setSettings(ret.defaults);
      })
      .catch((e: unknown) => setOffline(e instanceof ApiError ? e.message : String(e)));
  }, []);

  useEffect(() => {
    localStorage.setItem(PREFS, JSON.stringify({ model, judgeOn, judge, review } satisfies Prefs));
  }, [model, judgeOn, judge, review]);

  useEffect(() => {
    setRecent(loadChats().filter((c) => c.scope === SCOPE));
  }, [chat.turns.length, chat.id]);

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
  const canSend = !busy && !offline && !missing && !!model && draft.trim().length >= 2;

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
    reset(SCOPE);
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
                  setRecent(loadChats().filter((x) => x.scope === SCOPE));
                }}
              >
                ×
              </button>
            </li>
          ))}
          {!recent.length && <li className="muted small rail-empty">Your chats appear here.</li>}
        </ul>
        <p className="rail-foot muted small">MAS610 only. Other workspaces: the Streamlit app.</p>
      </aside>

      <section className="chat-main">
        <header className="chat-bar">
          <div className="chat-title">
            <strong>MAS 610 assistant</strong>
            <span className="muted small">offline · cites every claim</span>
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
        {missing && !offline && (
          <div className="callout warn small">The MAS610 workspace is not ready on this machine. Build it in the Streamlit app first.</div>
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
              <h1>Ask about MAS Notice 610</h1>
              <p className="muted">
                Reports, cells, rules and deadlines. Every answer shows how it was found, cites its passages, and can
                be judged. Ask follow-ups: the chat remembers the conversation.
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
            placeholder={chat.turns.length ? "Ask a follow-up…" : "Ask about a report, a cell, a rule…"}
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
