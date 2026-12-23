"""A single session's cancellable queue. Only the UI thread calls Streamlit."""

from threading import Event, Thread


class Cancelled(Exception):
    pass


class IndexJob:
    def __init__(self, jobs, rewrite=False):
        self.jobs = jobs
        self.rewrite = rewrite
        self.cancel = Event()
        self.done = Event()
        self.progress = (0.0, "Starting…")
        self.loaded = {}
        self.completed = 0
        self.error = None
        self.position = 0
        self.failures = []
        self.cancelled = False

    def start(self):
        Thread(target=self.run, daemon=True, name="rag-index").start()

    def checkpoint(self):
        if self.cancel.is_set():
            raise Cancelled()

    def report(self, message, fraction=0):
        self.checkpoint()
        label, method, _ = self.jobs[self.position]
        self.progress = ((self.position + fraction) / len(self.jobs),
                         f"{self.position + 1}/{len(self.jobs)} · {label} · {method} · {message}")

    def embedding(self, done, total):
        self.report(f"Embedding {done:,} of {total:,}", done / total)

    def run(self):
        try:
            for self.position, (label, method, pipeline) in enumerate(self.jobs):
                try:
                    self.report("Checking snapshot")
                    pipeline.index(progress=self.embedding, stage=self.report,
                                   rebuild=self.rewrite, checkpoint=self.checkpoint)
                    self.report(f"Loading vectors into {pipeline.config.vector_backend}")
                    pipeline.load_vectors(self.loaded, self.checkpoint)
                    self.completed += 1
                except Cancelled:
                    raise
                except Exception as exc:
                    self.failures.append(f"{label} · {method} · {exc}. If the file cannot be read, clean it up and re-upload it.")
        except Cancelled:
            self.cancelled = True
        finally:
            self.error = "\n".join(self.failures) or None
            self.done.set()
