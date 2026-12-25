"""Spans for one question: what ran, in what order, how long, what it found, what failed.

    with tracing.run("ask", question=q) as trace:
        with tracing.span("retrieve", kind="stage") as s:
            s.set(passages=8)

Without an active run every call is a cheap no-op, so code can be instrumented everywhere. Listeners receive
each start and end event as it happens (the API streams them to the browser).
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar, copy_context
from dataclasses import dataclass, field
import functools
import itertools
import threading
import time

KINDS = ("run", "stage", "model", "tool", "check", "store")
MAX_TEXT = 2000
MAX_ITEMS = 20

_trace: ContextVar["Trace | None"] = ContextVar("rag_trace", default=None)
_parent: ContextVar[str | None] = ContextVar("rag_span", default=None)
_ids = itertools.count(1)


def _small(value):
    """Keep attributes readable and bounded: long text is cut, long lists are shortened."""
    if isinstance(value, str):
        return value if len(value) <= MAX_TEXT else value[:MAX_TEXT] + "…"
    if isinstance(value, (list, tuple, set)):
        items = list(value)
        return [_small(v) for v in items[:MAX_ITEMS]] + ([f"… {len(items) - MAX_ITEMS} more"] if len(items) > MAX_ITEMS else [])
    if isinstance(value, dict):
        return {str(k): _small(v) for k, v in list(value.items())[:MAX_ITEMS]}
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return _small(str(value))


@dataclass
class Span:
    id: str
    name: str
    kind: str
    parent: str | None
    start: float
    end: float | None = None
    status: str = "running"
    attrs: dict = field(default_factory=dict)
    error: str = ""
    _trace: "Trace | None" = field(default=None, repr=False)

    def set(self, **attrs) -> "Span":
        self.attrs.update({k: _small(v) for k, v in attrs.items()})
        return self

    def add(self, key: str, amount: float) -> "Span":
        """Add to a numeric attribute, e.g. tokens over several calls."""
        self.attrs[key] = self.attrs.get(key, 0) + amount
        return self

    @property
    def ms(self) -> float | None:
        return None if self.end is None else round((self.end - self.start) * 1000, 1)

    def as_dict(self) -> dict:
        return {"id": self.id, "name": self.name, "kind": self.kind, "parent": self.parent,
                "start": self.start, "end": self.end, "ms": self.ms, "status": self.status,
                "attrs": self.attrs, "error": self.error}


class _NoSpan:
    """Returned when no run is active: accepts every call, records nothing."""
    id = None
    attrs: dict = {}

    def set(self, **attrs):
        return self

    def add(self, key, amount):
        return self


NO_SPAN = _NoSpan()


class Trace:
    def __init__(self, name: str, listeners=()):
        self.name = name
        self.spans: list[Span] = []
        self.by_id: dict[str, Span] = {}
        self.listeners = list(listeners)
        self._lock = threading.Lock()

    def _emit(self, event: str, span: Span):
        payload = {"event": event, "span": span.as_dict()}
        for listener in list(self.listeners):
            try:
                listener(payload)
            except Exception:  # a broken listener must never break a question
                pass

    def open(self, name: str, kind: str, parent: str | None, attrs: dict) -> Span:
        span = Span(f"s{next(_ids)}", name, kind if kind in KINDS else "stage", parent, time.time(), _trace=self)
        span.set(**attrs)
        with self._lock:
            self.spans.append(span)
            self.by_id[span.id] = span
        self._emit("span.start", span)
        return span

    def close(self, span: Span, status: str = "ok", error: str = ""):
        span.end, span.status, span.error = time.time(), status, error
        self._emit("span.end", span)

    def tree(self) -> list[dict]:
        return [s.as_dict() for s in self.spans]

    def totals(self) -> dict:
        """Tokens, cost and model time over every model span."""
        models = [s for s in self.spans if s.kind == "model" and s.end]
        return {"tokens_in": sum(s.attrs.get("tokens_in", 0) for s in models),
                "tokens_out": sum(s.attrs.get("tokens_out", 0) for s in models),
                "cost_usd": round(sum(s.attrs.get("cost_usd", 0) for s in models), 6),
                "model_ms": round(sum(s.ms or 0 for s in models), 1),
                "steps": len(self.spans)}


def current() -> Trace | None:
    return _trace.get()


def active() -> bool:
    return _trace.get() is not None


def note(**attrs) -> None:
    """Add facts to the innermost open step, e.g. token counts from deep inside a model call."""
    trace, parent = _trace.get(), _parent.get()
    if trace is not None and parent in trace.by_id:
        trace.by_id[parent].set(**attrs)


def _describe(exc: BaseException) -> str:
    text = str(exc).splitlines()[0] if str(exc) else ""
    return f"{type(exc).__name__}: {text}"[:300]


@contextmanager
def run(name: str = "run", listeners=(), **attrs):
    """Start a trace with a root span. Nested `span()` calls attach to it."""
    trace = Trace(name, listeners)
    root = trace.open(name, "run", None, attrs)
    t_token, p_token = _trace.set(trace), _parent.set(root.id)
    try:
        yield trace
    except BaseException as exc:
        trace.close(root, "error", _describe(exc))
        raise
    else:
        trace.close(root)
    finally:
        _trace.reset(t_token)
        _parent.reset(p_token)


@contextmanager
def span(name: str, kind: str = "stage", **attrs):
    """One step. Errors are recorded and re-raised. Mark a step skipped with `s.set(skipped=True)`."""
    trace = _trace.get()
    if trace is None:
        yield NO_SPAN
        return
    item = trace.open(name, kind, _parent.get(), attrs)
    token = _parent.set(item.id)
    try:
        yield item
    except BaseException as exc:
        trace.close(item, "error", _describe(exc))
        raise
    else:
        trace.close(item, "skipped" if item.attrs.get("skipped") else "ok")
    finally:
        _parent.reset(token)


def traced(name: str, kind: str = "stage"):
    """Decorator form of `span`."""
    def wrap(func):
        @functools.wraps(func)
        def inner(*args, **kwargs):
            with span(name, kind):
                return func(*args, **kwargs)
        return inner
    return wrap


def bind(func):
    """Carry the current trace and parent span into another thread: `pool.submit(tracing.bind(f), x)`."""
    context = copy_context()
    return lambda *a, **k: context.run(func, *a, **k)


__all__ = ["NO_SPAN", "Span", "Trace", "active", "bind", "current", "note", "run", "span", "traced"]
