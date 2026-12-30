import json
import os
from base64 import b64encode
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from hashlib import sha256

from opentelemetry import trace
from opentelemetry.context import Context
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from srs.domain.errors import InvalidInput, Problem

_tracer: trace.Tracer = trace.NoOpTracer()
_root: ContextVar[trace.Span] = ContextVar("srs_root", default=trace.INVALID_SPAN)
_active: ContextVar[trace.Span] = ContextVar("srs_active", default=trace.INVALID_SPAN)


def inputs(current: trace.Span, **values: object) -> None:
    if current.is_recording():
        current.set_attribute(
            "langfuse.observation.input", json.dumps(values, ensure_ascii=False)
        )


def outputs(current: trace.Span, **values: object) -> None:
    if current.is_recording():
        current.set_attribute(
            "langfuse.observation.output", json.dumps(values, ensure_ascii=False)
        )


def run_reference(value: str) -> str:
    return sha256(value.encode()).hexdigest()[:16]


def film(movie: dict) -> dict:
    item = {"tmdb_id": movie["tmdb_id"], "strategies": movie.get("strategies", [])}
    if os.getenv("SRS_TRACE_CATALOG_TITLES") == "true":
        item["title"] = (movie.get("title") or "")[:160]
    return item


@contextmanager
def tracing() -> Generator[None, None, None]:
    global _tracer
    public = os.getenv("LANGFUSE_PUBLIC_KEY", "").strip()
    secret = os.getenv("LANGFUSE_SECRET_KEY", "").strip()
    if not public and not secret:
        yield
        return
    if not (public and secret):
        raise RuntimeError("Both Langfuse keys are required for tracing")
    auth = b64encode(f"{public}:{secret}".encode()).decode()
    exporter = OTLPSpanExporter(
        endpoint="https://cloud.langfuse.com/api/public/otel/v1/traces",
        headers={"Authorization": f"Basic {auth}"},
        timeout=4,
    )
    provider = TracerProvider(
        resource=Resource({"service.name": "steerable-cinema"}), shutdown_on_exit=False
    )
    provider.add_span_processor(BatchSpanProcessor(exporter))
    previous = _tracer
    try:
        _tracer = provider.get_tracer("srs")
        yield
    finally:
        _tracer = previous
        provider.shutdown()


@contextmanager
def span(
    name: str, kind: str = "span", *, root: bool = False
) -> Generator[trace.Span, None, None]:
    with _tracer.start_as_current_span(
        name,
        context=Context()
        if root
        else trace.set_span_in_context(_active.get(), Context()),
        record_exception=False,
        set_status_on_exception=False,
    ) as current:
        current.set_attribute("langfuse.observation.type", kind)
        parent = _active.set(current)
        token = _root.set(current) if root else None
        try:
            yield current
        except (Problem, InvalidInput) as exc:
            code = exc.code if isinstance(exc, Problem) else "invalid_input"
            outputs(current, status="rejected", code=code)
            current.set_attribute("langfuse.observation.level", "WARNING")
            raise
        except Exception as exc:
            outputs(current, status="failed", exception=type(exc).__name__)
            current.set_status(trace.StatusCode.ERROR, type(exc).__name__)
            raise
        finally:
            _active.reset(parent)
            if token is not None:
                _root.reset(token)


def feedback(reaction: str) -> None:
    _root.get().set_attribute("feedback.reaction", reaction)


def session(identifier: str, round_number: int) -> None:
    current = _root.get()
    current.set_attribute("langfuse.session.id", identifier)
    current.set_attribute("langfuse.trace.metadata.round", round_number)
