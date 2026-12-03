"""Application settings related files."""

from functools import cache
from typing import Any
from urllib.parse import urlsplit

from pydantic import SecretStr
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Application settings for this service."""

    log_level: str = "INFO"
    log_json_format: bool = False
    log_plain_traceback: bool = False
    project_name: str = "Agentic Platform"
    metrics_port: int = 9000
    database_url: str = "sqlite:///./agentic-base.db"
    """PostgreSQL in every deployed environment; SQLite locally so the service runs with no infrastructure."""

    auth: str = "tokens"
    """``tokens`` requires a bearer token from ``api_tokens`` on every data route; ``none`` turns the
    check off, for local development only. See src/agentic_base/auth.py."""
    api_tokens: SecretStr = SecretStr("")
    """JSON: ``{"<token>": ["tenant", ...]}``, ``"*"`` for every tenant; or ``{"<token>":
    {"tenants": [...], "label_sources": ["official_harness", ...]}}`` for a token that may also
    assert citable outcomes — the list shape grants none. From the platform's secret management,
    never a file in the image. With ``auth=tokens`` and none set, data routes refuse."""

    source_digest_keys: SecretStr = SecretStr("")
    """``id:secret`` pairs, comma-separated, for the keyed digest a ``source_key`` is compared with.
    The first key signs new records; the others only check records they signed, so a key is rotated
    by putting the new one first and dropping the old one later. Each secret has at least 32
    characters and no comma. Make each secret random, for example with
    ``python -c "import secrets; print(secrets.token_urlsafe(32))"``. Give a new secret a new id. If
    an id's secret changes, the service refuses a record sent again whose first copy that id signed.
    The refusal says that the secret has changed. When it is empty, a record that carries a
    ``source_key`` is refused. From the platform's secret management, like ``api_tokens``."""

    redaction: str = "none"
    """``none``; ``patterns`` for credentials, contact details, bank numbers and identifiers only;
    ``names`` to add people and places, with the detectors below. See docs/architecture/redaction.md."""
    redaction_llm_url: str = ""
    """An OpenAI-compatible endpoint, for example a Willma base URL ending in ``/v1``."""
    redaction_llm_api_key: SecretStr = SecretStr("")
    redaction_llm_model: str = ""
    redaction_llm_timeout_s: float = 300.0
    """Per request. Match the endpoint's proxy read timeout: waiting longer only receives its 504."""
    redaction_llm_chunk_words: int = 1500
    redaction_llm_concurrency: int = 4
    redaction_llm_cooldown_s: float = 60.0
    """After a failure, how long writes go straight to the fallback without trying the model."""
    redaction_gliner_model: str = ""
    """The fallback. Needs gliner and torch installed in the image."""
    redaction_gliner_revision: str = ""
    redaction_gliner_device: str = "auto"
    """``auto`` is the GPU when torch sees one, else the CPU; or ``cpu``, ``cuda``, ``cuda:N``."""
    redaction_entities: str = ""
    """Comma-separated entity types. Empty means every type the redactor knows."""
    redaction_allow_list: str = ""
    """Comma-separated terms never redacted: the site's cluster, partition and service names."""

    retention_policies: str = ""
    """JSON: ``{"tenant": days, "*": days}``, how long each tenant's transcripts are kept. Read by
    ``agentic-base-retention``; a policy under 183 days is refused. Empty means nothing is swept."""

    cors_origins: str = ""
    """Comma-separated origins a browser page may read this service from. Empty, the default,
    sends no CORS headers, so a page on another origin cannot read the runs even when the
    service itself asks for no token; Python clients and the MCP server are unaffected."""

    mcp_tenants: str = ""
    """Comma-separated tenants ``agentic-base-mcp`` may serve, ``"*"`` for every tenant, the same
    grant shape as ``api_tokens``. Empty refuses to start, and ``*`` starts with a warning, the
    same rule as ``auth``. See src/agentic_base/mcp/server.py."""


def _without_password(url: str) -> str:
    """The URL with its password, if it carries one, replaced; everything else as written."""
    password = urlsplit(url).password
    return url.replace(f":{password}@", ":***@", 1) if password else url


def loggable(settings: Settings) -> dict[str, Any]:
    """The settings as a log may carry them: secrets masked by their type, and the database
    password, which travels inside a plain URL, masked here."""
    dumped = settings.model_dump()
    dumped["database_url"] = _without_password(settings.database_url)
    return dumped


@cache
def get_settings() -> Settings:
    """Retrieve the application settings."""

    return Settings()
