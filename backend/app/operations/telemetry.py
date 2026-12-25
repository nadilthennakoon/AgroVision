import logging
from contextlib import contextmanager, nullcontext
from urllib.parse import urlsplit

from langfuse import Langfuse, propagate_attributes

LOG = logging.getLogger(__name__)


def langfuse_client(settings, *, required=False):
    if (
        urlsplit(settings.langfuse_url).scheme == "https"
        and settings.langfuse_public_key
        and settings.langfuse_secret_key
    ):
        return Langfuse(
            base_url=settings.langfuse_url.rstrip("/"),
            public_key=settings.langfuse_public_key,
            secret_key=settings.langfuse_secret_key,
            timeout=6,
            environment=f"agrovision-{settings.mode}",
        )
    if required:
        raise ValueError("Set the HTTPS Langfuse URL and project key pair")
    if settings.langfuse_url or settings.langfuse_public_key or settings.langfuse_secret_key:
        LOG.warning("langfuse_configuration_incomplete")
    return None


@contextmanager
def observation(client, kind, *, name=None):
    if client is None:
        yield None
    else:
        with client.start_as_current_observation(name=name or kind, as_type=kind) as span:
            yield span


def case_context(client, incident_id):
    return propagate_attributes(session_id=incident_id) if client else nullcontext()


def apply_observation(client, item):
    if client is None:
        return
    kind = item["kind"]
    if kind == "generation":
        with observation(client, "generation", name="openai") as span:
            span.update(
                model=item["model"],
                metadata={"provider_latency_ms": item["elapsed_ms"]},
                usage_details={"input": item["input_tokens"], "output": item["output_tokens"]},
            )
    elif kind == "tool":
        with observation(client, "tool", name=item["name"]) as span:
            span.update(metadata={"outcome": item["outcome"]})
