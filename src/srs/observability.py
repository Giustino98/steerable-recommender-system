import os
from base64 import b64encode
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from opentelemetry import trace
from opentelemetry.context import Context
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

_tracer: trace.Tracer = trace.NoOpTracer()
_root: ContextVar[trace.Span] = ContextVar("srs_root", default=trace.INVALID_SPAN)


def configure() -> None:
    global _tracer
    public = os.getenv("LANGFUSE_PUBLIC_KEY", "").strip()
    secret = os.getenv("LANGFUSE_SECRET_KEY", "").strip()
    if not public and not secret:
        return
    if not (public and secret):
        raise RuntimeError("Both Langfuse keys are required for tracing")
    auth = b64encode(f"{public}:{secret}".encode()).decode()
    exporter = OTLPSpanExporter(
        endpoint="https://cloud.langfuse.com/api/public/otel/v1/traces",
        headers={"Authorization": f"Basic {auth}"},
        timeout=4,
    )
    provider = TracerProvider(resource=Resource({"service.name": "steerable-cinema"}))
    provider.add_span_processor(BatchSpanProcessor(exporter))
    _tracer = provider.get_tracer("srs")


@contextmanager
def span(name: str, *, root: bool = False) -> Iterator[trace.Span]:
    with _tracer.start_as_current_span(
        name,
        context=Context()
        if root
        else trace.set_span_in_context(_root.get(), Context()),
        record_exception=False,
        set_status_on_exception=False,
    ) as current:
        token = _root.set(current) if root else None
        try:
            yield current
        except Exception as exc:
            current.set_status(trace.StatusCode.ERROR, type(exc).__name__)
            raise
        finally:
            if token is not None:
                _root.reset(token)


def feedback(reaction: str) -> None:
    _root.get().set_attribute("feedback.reaction", reaction)


def session(identifier: str, round_number: int) -> None:
    current = _root.get()
    current.set_attribute("langfuse.session.id", identifier)
    current.set_attribute("langfuse.trace.metadata.round", round_number)
