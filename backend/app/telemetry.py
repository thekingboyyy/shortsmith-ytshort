"""Optional OTLP traces; payloads, filenames, credentials and transcripts excluded."""
from contextlib import contextmanager
from functools import wraps
import os

from .config import settings

_provider = None
_pid = None


@contextmanager
def span(name, **attributes):
    global _provider, _pid
    endpoint = settings().otel_endpoint
    if not endpoint:
        yield None
        return
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    if _pid != os.getpid():
        _provider = TracerProvider(resource=Resource.create({"service.name": "shortsmith"}))
        _provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint, timeout=3)))
        _pid = os.getpid()
    with _provider.get_tracer("shortsmith").start_as_current_span(name, attributes=attributes, record_exception=False, set_status_on_exception=False) as value:
        try:
            yield value
        except Exception:
            value.set_attribute("operation.failed", True)
            raise


def traced(name):
    def decorate(function):
        @wraps(function)
        def wrapped(*args, **kwargs):
            with span(name):
                try:
                    return function(*args, **kwargs)
                finally:
                    if _provider:
                        _provider.force_flush(timeout_millis=1000)
        return wrapped
    return decorate
