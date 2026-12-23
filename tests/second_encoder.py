"""A stand-in second embedding model, so tests can check that encoders never share an index."""

from contextlib import ExitStack, contextmanager
from unittest.mock import patch

from rag_core import local_models
from rag_core.local_models import Model

SECOND = "disk:second-test-encoder"
SPEC = {"roles": ["embedding"], "name": "Test/Second-Encoder", "filename": "Second-Encoder",
        "description": "Test-only second encoder"}


@contextmanager
def second_encoder():
    model = Model(SPEC["name"], SPEC["filename"], SPEC["description"])
    with ExitStack() as stack:
        stack.enter_context(patch.dict(local_models.DISK, {SECOND: SPEC}))
        stack.enter_context(patch.dict(local_models.MODELS, {SECOND: model}))
        stack.enter_context(patch.dict(local_models.EMBEDDERS, {SECOND: model}))
        yield
