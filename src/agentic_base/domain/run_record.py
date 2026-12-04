"""The stored run record — one row per agent run.

This module is the *service's* persistence. The vocabulary and the rules live in
:mod:`agentic_base.domain.outcomes` and do not import a database, because a consumer must be able to take
the discipline without taking the storage. Importing this module costs you SQLModel; importing
``outcomes`` costs you nothing beyond pydantic. Consumers want the second.

A row carries three things nothing else on the platform carries:

* **the transcript the model actually received**, including the assembled system prompt, which
  is what makes a run replayable and attributable to a configuration;
* **the provenance of its outcome label** — who decided, not just what was decided;
* **the provenance of its environment** — model, endpoint, precision, code revision, and a
  fingerprint of the configuration that defines the arm.

Two fields exist because their absence cost something real and are worth naming here:

``degraded``
    Every automated verdict records whether it was produced by a working instrument. A scorer
    that fails open returns a result-shaped answer indistinguishable from a real one; this flag
    is the only thing that separates them afterwards.

``instrument``
    Which implementation actually ran. A path that silently substitutes a fallback is
    indistinguishable later from one that was chosen deliberately, and surfaces months on as
    unexplained variance between arms.
"""

from __future__ import annotations

import enum
import hashlib
import hmac
import json
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from pydantic import ValidationError
from sqlalchemy import JSON, Column, DateTime, Index, text
from sqlalchemy import Enum as SAEnum
from sqlalchemy.types import TypeDecorator
from sqlmodel import Field, SQLModel

from agentic_base.domain.outcomes import (
    CITABLE_LABEL_SOURCES,
    EXCLUDED_STATUSES,
    Approval,
    DataClass,
    IsolationTier,
    Judgeable,
    LabelAuthority,
    LabelSource,
    LabelUpdate,
    RunRecordCreate,
    RunStatus,
    authority_of,
    exclusion_channel,
    is_citable,
    is_excluded,
    mlflow_source_type,
)

__all__ = [
    "Approval",
    "CITABLE_LABEL_SOURCES",
    "DataClass",
    "EXCLUDED_STATUSES",
    "IsolationTier",
    "Judgeable",
    "LabelAuthority",
    "LabelSource",
    "LabelUpdate",
    "RunRecord",
    "RunRecordCreate",
    "RunStatus",
    "authority_of",
    "exclusion_channel",
    "is_citable",
    "is_excluded",
    "mlflow_source_type",
    "DigestKeys",
    "payload_or_none",
    "to_record",
]

logger = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(UTC)


def _stored_as_value(enum_type: type[enum.Enum]) -> SAEnum:
    """An enum column holding the member's value as a plain string.

    Not a database enum type: adding a member, as the label sources have been added to, would then
    need a migration that altered the type, and a migration check comparing tables cannot see a
    missing member. The models validate what is written, so the column only has to store it.
    """
    return SAEnum(
        enum_type,
        native_enum=False,
        create_constraint=False,
        length=64,
        values_callable=lambda members: [m.value for m in members],
    )


class UTCDateTime(TypeDecorator[datetime]):
    """A timestamp that comes back with its zone.

    Every time here is written in UTC. SQLite stores no zone and hands the value back naive, so a
    record read back, or exported for someone else, would say when without saying in which zone.
    """

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_result_value(
        self, value: datetime | None, dialect: Any
    ) -> datetime | None:
        if value is not None and value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value


# `table=True` is SQLModel's own subclass kwarg. The pydantic plugin does not model it and
# SQLModel ships no plugin of its own, so the checker sees an unknown argument to
# `__init_subclass__`. Scoped to the line rather than silenced repository-wide.
class RunRecord(SQLModel, table=True):  # type: ignore[call-arg]
    """One agent run, as stored."""

    __tablename__ = "run_record"
    __table_args__ = (
        # A writer's key names one record of its tenant. Records without a key are not compared.
        Index(
            "uq_run_record_tenant_source_key",
            "tenant",
            "source_key",
            unique=True,
            sqlite_where=text("source_key != ''"),
            postgresql_where=text("source_key != ''"),
        ),
    )

    run_id: str = Field(default_factory=lambda: uuid.uuid4().hex, primary_key=True)
    created_at: datetime = Field(
        default_factory=_now, sa_column=Column(UTCDateTime, index=True, nullable=False)
    )

    # --- tenancy and grouping -------------------------------------------------
    tenant: str = Field(index=True, description="Owning project or research group.")
    item: str = Field(
        default="",
        index=True,
        description="The unit of work: a benchmark task, a merge request, a ticket. Pairing key.",
    )
    arm: str = Field(
        default="",
        index=True,
        description="What is being compared: a benchmark arm, or an agent version or model.",
    )
    arm_fingerprint: str = Field(
        default="",
        index=True,
        description=(
            "Digest of the configuration that defines the arm. Two runs sharing a label but "
            "not a fingerprint were not the same experiment and must never be pooled."
        ),
    )

    # --- what joins it to its spans and its conversation ----------------------
    trace_id: str = Field(default="", index=True)
    conversation_id: str = Field(default="", index=True)
    source_key: str = Field(default="")
    source_digest: str = Field(default="", exclude=True)
    """``<key id>:<key check>:<HMAC-SHA256>`` of the record as its writer sent it, before redaction,
    so that a resent record can be told from a different one under the same key. The key check
    depends on the secret alone, so the service can tell a changed secret from changed content.
    Empty for a record without a key, and after an erasure.

    It is keyed, and never part of a response, because it is taken over text that redaction removed.
    A plain digest would let anyone who can read the rest of the row test guesses at that text
    against it, and in review a guessed e-mail address was confirmed that way."""
    # --- what the model saw ---------------------------------------------------
    system_prompt: str = Field(default="")
    messages: list[dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSON))

    # --- environment provenance ----------------------------------------------
    model: str = Field(default="", index=True)
    endpoint: str = Field(default="")
    precision: str = Field(default="")
    sampling: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    finish_reasons: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    code_revision: str = Field(default="")
    principal: str = Field(default="", index=True)
    classification: DataClass = Field(
        default=DataClass.UNCLASSIFIED, index=True, sa_type=_stored_as_value(DataClass)
    )
    isolation_tier: IsolationTier = Field(
        default=IsolationTier.UNSPECIFIED, sa_type=_stored_as_value(IsolationTier)
    )
    redaction: str = Field(default="none")
    disclosure: str = Field(default="none")
    content_marking: str = Field(default="none")
    approvals: list[dict[str, Any]] = Field(
        default_factory=list, sa_column=Column(JSON)
    )
    component_versions: dict[str, str] = Field(
        default_factory=dict, sa_column=Column(JSON)
    )
    """Resolved version of every component whose change would change behaviour.

    One revision stops being enough the moment an application depends on a library that can move
    underneath it. A configuration fingerprint governs flags; it cannot see the version of
    imported code, so two runs can share a fingerprint, share a code revision, and still have run
    different software.

    That failure has a precedent worth stating: a study was protected by pinning a flag, and the
    commit that shipped the flag also rewrote the branch the flag selected between. The pin was
    real and the protection was not.

    So record what actually resolved. A run that cannot name its components is placeable only by
    date, which is the weakest form of placement there is.
    """

    # --- outcome --------------------------------------------------------------
    status: RunStatus = Field(
        default=RunStatus.COMPLETED, index=True, sa_type=_stored_as_value(RunStatus)
    )
    failure_kind: str = Field(
        default="", description="Free-form detail behind a non-completed status."
    )
    resolved: bool | None = Field(default=None)
    label_source: LabelSource = Field(
        default=LabelSource.UNLABELLED,
        index=True,
        sa_type=_stored_as_value(LabelSource),
    )
    labelled_at: datetime | None = Field(default=None, sa_column=Column(UTCDateTime))

    # --- honesty of the measurement itself ------------------------------------
    degraded: bool = Field(
        default=False,
        description=(
            "True when any automated verdict here came from a fallback or unavailable probe."
        ),
    )
    instrument: str = Field(
        default="", description="Which implementation actually produced the verdict."
    )

    # --- cost -----------------------------------------------------------------
    prompt_tokens: int = Field(default=0)
    completion_tokens: int = Field(default=0)
    cache_read_tokens: int = Field(default=0)
    cache_creation_tokens: int = Field(default=0)
    joules: float = Field(
        default=0.0,
        description=(
            "Energy attributable to this run. A separate axis from tokens and GPU-seconds: a "
            "run that spends more wall clock on the same accelerators emits no extra tokens "
            "and still costs more."
        ),
    )
    num_steps: int = Field(default=0)
    total_tool_calls: int = Field(default=0)
    elapsed_ms: float = Field(default=0.0)

    extra: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))

    erased_at: datetime | None = Field(default=None, sa_column=Column(UTCDateTime))
    """When the service erased this run's personal fields, or None.

    Only the service writes it. The retention sweep's exemption reads this column and nothing
    else: a writer-supplied claim in ``extra`` grants nothing, because a field a writer can set
    at creation would exempt a run from retention forever (and did, until it was measured).
    """

    # --- derived --------------------------------------------------------------
    # Thin delegations. The rules live in `outcomes` so they apply to a consumer's own record
    # type too; these exist so callers here read naturally.
    @property
    def excluded(self) -> bool:
        """Whether this run leaves its arm's denominator."""
        return is_excluded(self)

    @property
    def exclusion_channel(self) -> str:
        """The channel by which it left, or `included`."""
        return exclusion_channel(self)

    @property
    def channel(self) -> str:
        """The same, under the name the validity check reads, so a stored run is an observation."""
        return exclusion_channel(self)

    @property
    def citable(self) -> bool:
        """Whether this run's outcome may be reported as a result."""
        return is_citable(self)


DIGEST_KEY_MIN_CHARS = 32
"""The shortest secret ``SOURCE_DIGEST_KEYS`` accepts. A short secret could be found by trying
candidates against a stored digest, and the digest would then protect nothing."""

DIGEST_KEY_ID_MAX_CHARS = 16
"""The longest key id. An id names a key in a stored digest, so it is a short name."""

KEY_CHECK_CHARS = 8
"""How many hex characters of a key's check value a digest keeps. Eight are enough to see that the
secret under an id has changed. Anyone who can read a stored digest can test a guessed secret
against them, so each secret must be random."""

_KEY_CHECK_INPUT = b"key check"

_MALFORMED_KEY = (
    "SOURCE_DIGEST_KEYS has an entry that is not <id>:<secret>, with an id of letters, digits, "
    f"'-' and '_' up to {DIGEST_KEY_ID_MAX_CHARS} characters and a secret of at least "
    f"{DIGEST_KEY_MIN_CHARS} characters that holds no comma"
)


def _key_check(secret: bytes) -> str:
    check = hmac.new(secret, _KEY_CHECK_INPUT, hashlib.sha256).hexdigest()
    return check[:KEY_CHECK_CHARS]


def _is_key_id(text: str) -> bool:
    return (
        0 < len(text) <= DIGEST_KEY_ID_MAX_CHARS
        and text.replace("-", "").replace("_", "").isalnum()
    )


@dataclass(frozen=True)
class DigestKeys:
    """The keys a record's digest is taken with. The first signs new records; every key checks
    the records it signed, so a rotation refuses nothing until the old key is dropped."""

    keys: tuple[tuple[str, bytes], ...] = ()

    @classmethod
    def parse(cls, text: str) -> DigestKeys:
        """Read ``id:secret,id:secret``. A malformed entry is refused by its position in the list.
        The message quotes nothing of the entry, which could be its secret."""
        keys: list[tuple[str, bytes]] = []
        for position, entry in enumerate(
            (part.strip() for part in text.split(",")), start=1
        ):
            if not entry:
                continue
            key_id, separator, secret = entry.partition(":")
            key_id = key_id.strip()
            if (
                not separator
                or not _is_key_id(key_id)
                or len(secret) < DIGEST_KEY_MIN_CHARS
            ):
                raise ValueError(f"{_MALFORMED_KEY}: entry {position}")
            if any(known == key_id for known, _ in keys):
                raise ValueError(f"SOURCE_DIGEST_KEYS names the key {key_id!r} twice")
            keys.append((key_id, secret.encode("utf-8")))
        return cls(tuple(keys))

    def __bool__(self) -> bool:
        return bool(self.keys)

    def digests(self, payload: RunRecordCreate) -> dict[str, str]:
        """The record as its writer sent it, digested under every key, by key id.

        Taken before redaction: a detector built on a model need not redact the same text the same
        way twice, so a resent record compared after redaction could read as a different one.
        """
        content = json.dumps(
            payload.model_dump(mode="json"),
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return {
            key_id: ":".join(
                (
                    key_id,
                    _key_check(secret),
                    hmac.new(secret, content, hashlib.sha256).hexdigest(),
                )
            )
            for key_id, secret in self.keys
        }

    @property
    def signing(self) -> str:
        """The id of the key that signs new records."""
        return self.keys[0][0]


def to_record(payload: RunRecordCreate) -> RunRecord:
    """Build a stored row from a validated creation payload."""
    return RunRecord(**payload.model_dump(mode="json"))


def to_payload(record: RunRecord) -> RunRecordCreate:
    """The creation payload a stored row corresponds to, for the emitters that take one."""
    fields = set(RunRecordCreate.model_fields)
    return RunRecordCreate(
        **{k: v for k, v in record.model_dump().items() if k in fields}
    )


def payload_or_none(record: RunRecord) -> RunRecordCreate | None:
    """:func:`to_payload`, or None with a logged warning when the stored row no longer passes
    the creation rules. A row written past a rule must cost its own reader, not crash every
    consumer of the tenant's corpus."""
    try:
        return to_payload(record)
    except ValidationError as exc:
        reasons = "; ".join(str(e.get("msg", "")) for e in exc.errors()) or str(exc)
        logger.warning(
            "run %s does not pass the rules POST /runs enforces and was skipped: %s",
            record.run_id,
            reasons,
        )
        return None
