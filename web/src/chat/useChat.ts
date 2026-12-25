// One chat: its turns, each a live run folded by the shared run reducer. Chats are kept in localStorage as
// ids only (question + run id per turn); a reopened chat reloads each turn from the server's saved runs.
import { useCallback, useEffect, useEffectEvent, useReducer, useRef } from "react";
import { api, followRun } from "../api";
import { emptyRun, runReducer, type RunAction, type RunState } from "../runState";
import type { AskBody } from "../types";

export interface Turn {
  id: string;
  question: string;
  runId: string | null;
  run: RunState;
  startError: string;
}

export interface ChatMeta {
  id: string;
  title: string;
  scope: string;
  created: number;
  turns: { id: string; question: string; runId: string | null }[];
}

interface ChatState {
  id: string;
  scope: string;
  created: number;
  turns: Turn[];
}

type Action =
  | { type: "new"; scope: string }
  | { type: "open"; meta: ChatMeta }
  | { type: "ask"; turn: Turn }
  | { type: "started"; turnId: string; runId: string }
  | { type: "failed"; turnId: string; message: string }
  | { type: "run"; turnId: string; action: RunAction };

const STORE = "kc.chats.v1";
const MAX_CHATS = 30;
const HISTORY = 6; // earlier turns sent with a follow-up

const newId = () => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;
const fresh = (scope: string): ChatState => ({ id: newId(), scope, created: Date.now(), turns: [] });

function reducer(state: ChatState, action: Action): ChatState {
  switch (action.type) {
    case "new":
      return fresh(action.scope);
    case "open":
      return {
        id: action.meta.id,
        scope: action.meta.scope,
        created: action.meta.created,
        turns: action.meta.turns.map((t) => ({ ...t, run: { ...emptyRun, status: "queued" }, startError: "" })),
      };
    case "ask":
      return { ...state, turns: [...state.turns, action.turn] };
    case "started":
      return { ...state, turns: state.turns.map((t) => (t.id === action.turnId ? { ...t, runId: action.runId } : t)) };
    case "failed":
      return {
        ...state,
        turns: state.turns.map((t) =>
          t.id === action.turnId ? { ...t, startError: action.message, run: { ...t.run, done: true, status: "error" } } : t,
        ),
      };
    case "run":
      return {
        ...state,
        turns: state.turns.map((t) => (t.id === action.turnId ? { ...t, run: runReducer(t.run, action.action) } : t)),
      };
  }
}

export function loadChats(): ChatMeta[] {
  try {
    const raw = JSON.parse(localStorage.getItem(STORE) ?? "[]");
    return Array.isArray(raw) ? (raw as ChatMeta[]) : [];
  } catch {
    return [];
  }
}

function saveChat(state: ChatState) {
  if (!state.turns.length) return;
  const meta: ChatMeta = {
    id: state.id,
    title: state.turns[0].question.slice(0, 80),
    scope: state.scope,
    created: state.created,
    turns: state.turns.filter((t) => t.runId).map(({ id, question, runId }) => ({ id, question, runId })),
  };
  const others = loadChats().filter((c) => c.id !== meta.id);
  localStorage.setItem(STORE, JSON.stringify([meta, ...others].slice(0, MAX_CHATS)));
}

export function forgetChat(id: string) {
  localStorage.setItem(STORE, JSON.stringify(loadChats().filter((c) => c.id !== id)));
}

export interface AskOptions extends Omit<AskBody, "scope" | "question" | "conversation" | "history"> {}

export function useChat(initialScope: string) {
  const [chat, dispatch] = useReducer(reducer, initialScope, fresh);
  const streams = useRef(new Map<string, () => void>());

  // Stable handlers for the event streams: they always see the latest dispatch without re-subscribing.
  const onEvent = useEffectEvent((turnId: string, runId: string, action: RunAction) => {
    dispatch({ type: "run", turnId, action });
    if (action.type === "event" && action.event.event === "done") {
      streams.current.delete(turnId);
      api
        .run(runId)
        .then((run) => dispatch({ type: "run", turnId, action: { type: "details", run } }))
        .catch(() => undefined);
    }
  });

  const follow = useCallback((turnId: string, runId: string) => {
    streams.current.get(turnId)?.();
    const stop = followRun(
      runId,
      (event) => onEvent(turnId, runId, { type: "event", event }),
      (message) => onEvent(turnId, runId, { type: "fail", message }),
    );
    streams.current.set(turnId, stop);
  }, []);

  useEffect(() => {
    const open = streams.current;
    return () => open.forEach((stop) => stop());
  }, []);

  useEffect(() => saveChat(chat), [chat]);

  const ask = useCallback(
    async (question: string, options: AskOptions) => {
      const turn: Turn = { id: newId(), question, runId: null, run: { ...emptyRun, status: "queued" }, startError: "" };
      // The earlier answered turns give a follow-up its meaning ("and for SGD?").
      const history = chat.turns
        .filter((t) => t.run.result?.answer)
        .slice(-HISTORY)
        .map((t) => ({ question: t.run.standalone || t.question, answer: t.run.result?.answer ?? "" }));
      dispatch({ type: "ask", turn });
      try {
        const { id } = await api.startRun({ ...options, scope: chat.scope, question, conversation: chat.id, history });
        dispatch({ type: "started", turnId: turn.id, runId: id });
        follow(turn.id, id);
      } catch (e) {
        dispatch({ type: "failed", turnId: turn.id, message: e instanceof Error ? e.message : String(e) });
      }
    },
    [chat.id, chat.scope, chat.turns, follow],
  );

  const open = useCallback((meta: ChatMeta) => {
    streams.current.forEach((stop) => stop());
    streams.current.clear();
    dispatch({ type: "open", meta });
    for (const t of meta.turns) {
      if (!t.runId) continue;
      const runId = t.runId;
      api
        .run(runId)
        .then((run) => {
          dispatch({ type: "run", turnId: t.id, action: { type: "load", run } });
          if (!["done", "error", "cancelled"].includes(run.status)) follow(t.id, runId); // still running
        })
        .catch(() => dispatch({ type: "failed", turnId: t.id, message: "This run is no longer on the server." }));
    }
  }, [follow]);

  const reset = useCallback((scope: string) => {
    streams.current.forEach((stop) => stop());
    streams.current.clear();
    dispatch({ type: "new", scope });
  }, []);

  const approved = useCallback((turnId: string, ids: string[]) => dispatch({ type: "run", turnId, action: { type: "approved", ids } }), []);

  return { chat, ask, open, reset, approved };
}
