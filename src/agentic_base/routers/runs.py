"""Endpoints for run records and comparison validity."""

import enum
import hmac
import json
import tempfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cache
from pathlib import Path
from typing import Any, Literal, NamedTuple, TypeVar
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ValidationError
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select
from starlette import status

from agentic_base.auth import Access, caller_access
from agentic_base.config import get_settings
from agentic_base.db import get_session
from agentic_base.domain import audit
from agentic_base.domain.outcomes import DataClass
from agentic_base.domain.retention import accept_claimed_erasure, was_erased
from agentic_base.domain.run_record import (
    Approval,
    DigestKeys,
    LabelUpdate,
    RunRecord,
    RunRecordCreate,
    payload_or_none,
    to_record,
)
from agentic_base.domain.validity import check_comparison, report_as_dict
from agentic_base.limits import get_limits
from agentic_base.provenance import to_openlineage, to_process_run_crate, to_prov
from agentic_base.redaction.configured import get_redactor
from agentic_base.redaction.redact import (
    RedactionUnavailable,
    Redactor,
    add_counts,
    redact_approval,
    redact_run,
)

router = APIRouter(prefix="/runs", tags=["runs"])

_T = TypeVar("_T")


def _visible_run(session: Session, run_id: str, access: Access) -> RunRecord:
    """The run, or 404 when it does not exist or belongs to a tenant this caller may not use.

    The same answer for both, so a token cannot learn that another tenant's run exists.
    """
    record = session.get(RunRecord, run_id)
    if record is None or not access.allows(record.tenant):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="run not found"
        )
    return record


def _write(
    session: Session,
    tenant: str,
    change: Callable[[], RunRecord],
    event: str,
    actor: str,
) -> RunRecord:
    """Make a change and write its audit entry together, or neither.

    The tenant's chain is held before *change* reads the run, so the change is made to what the
    last writer left, and its entry describes the row as written. Two writers that read the same
    last entry still cannot both chain to it: the conflict can surface at any flush, so it is
    caught around all of them, and the write is tried again on fresh state before the caller is
    told to retry.
    """
    for _ in range(max(1, get_limits().write_attempts)):
        try:
            audit.lock(session, tenant)
            record = change()
            session.add(record)
            audit.append(session, record, event, actor)
            session.commit()
        except IntegrityError:
            session.rollback()
        else:
            session.refresh(record)
            return record
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail="another write to this tenant landed first; retry",
        headers={"Retry-After": "1"},
    )


def _current(session: Session, run_id: str) -> RunRecord:
    """The run as the database holds it now, not as this session first read it."""
    record = session.get(RunRecord, run_id, populate_existing=True)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="run not found"
        )
    return record


class ChannelSpreadResponse(BaseModel):
    """One exclusion channel that fell unevenly across arms."""

    channel: str
    rate_by_arm: dict[str, float]
    lowest_arm: str
    highest_arm: str
    ratio: float | None
    """Highest rate over lowest; null when the lowest arm has none, since JSON has no infinity.
    A diagnostic: the interval below is what decided."""
    absolute_difference: float
    interval_low: float
    interval_high: float
    """95% Newcombe score interval on the rate difference between the extreme arms."""
    description: str


class ArmFlowResponse(BaseModel):
    """One arm's row of the CONSORT flow: attempted, left and why, and what remains."""

    arm: str
    assessed: int
    excluded: dict[str, int]
    analysed: int
    description: str


class ValidityResponse(BaseModel):
    """The verdict, with the two fields a reader must not have to infer.

    `sound` and `could_have_flagged` are derived on the domain object and are stated
    explicitly here, because a verdict that is absent from a response reads as a pass. The
    shape is :func:`agentic_base.domain.validity.report_as_dict`, the same one MCP serves.
    """

    sound: bool
    could_have_flagged: bool
    summary: str
    arms_examined: int
    channels_examined: int
    observations_examined: int
    paired_items: int
    total_items: int
    item_sets_comparable: bool
    """False when the arms share no item keys: what one arm never attempted was not counted,
    and the arms may not be attempting the same task set."""
    flagged: list[ChannelSpreadResponse]
    inconclusive: list[ChannelSpreadResponse]
    """Channels whose interval spans zero but is too wide to call: too little data, and not
    evidence of soundness."""
    flow: list[ArmFlowResponse]
    """The per-arm accounting the verdict rests on, present whatever the verdict."""


def _redact_or_refuse(
    classification: DataClass,
    redactor: Redactor,
    apply: Callable[[Redactor], _T],
    what: str,
) -> _T:
    """Redact, or refuse the write. A run classified public may be written with patterns alone
    when no detector for names can run, and its record says so; every other run is refused
    with 503, so nothing personal is stored under a redaction that did not happen."""
    try:
        return apply(redactor)
    except RedactionUnavailable as exc:
        patterns_only = getattr(redactor, "patterns_only", None)
        if classification is DataClass.PUBLIC and patterns_only is not None:
            return apply(patterns_only())
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"the {what} was not recorded: {exc}",
            headers={"Retry-After": "60"},
        ) from None


@cache
def get_digest_keys() -> DigestKeys:
    """The keys from ``SOURCE_DIGEST_KEYS``, read once. A malformed entry fails the start."""
    return DigestKeys.parse(get_settings().source_digest_keys.get_secret_value())


_NO_DIGEST_KEYS = (
    "this record was not written: it carries a source_key, and this service has no "
    "SOURCE_DIGEST_KEYS to tell a resent record from a different one. Send it without a "
    "source_key, or ask the service's operator to set the keys."
)


@dataclass(frozen=True)
class _Admitted:
    """A record that passed every check a write makes before it locks the tenant's chain."""

    payload: RunRecordCreate
    digests: dict[str, str]
    """The record as sent, digested under every configured key; empty without a ``source_key``."""
    signing: str
    """The id of the key whose digest a new row keeps."""
    claimed_erasure: datetime | None


def _admit(
    payload: RunRecordCreate,
    redactor: Redactor | None,
    access: Access,
    keys: DigestKeys,
) -> _Admitted:
    """Check and redact one record, or refuse it with the reason a single write gives."""
    for name, value in (
        ("tenant", payload.tenant),
        ("code_revision", payload.code_revision),
    ):
        # Required by the model, but a required string admits "". The recording client refuses
        # an empty one at construction; a direct HTTP client did not meet that rule until here.
        if not value.strip():
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"{name} is required and may not be empty",
            )
    access.require(payload.tenant)
    access.require_label_source(payload.label_source)
    if payload.source_key and not keys:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=_NO_DIGEST_KEYS
        )
    digests = keys.digests(payload) if payload.source_key else {}
    signing = keys.signing if keys else ""
    if redactor is not None:
        payload = _redact_or_refuse(
            payload.classification,
            redactor,
            lambda instrument: redact_run(payload, instrument),
            "run",
        )
    claimed_at = None
    if was_erased(payload):
        try:
            claimed_at = accept_claimed_erasure(payload)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
            ) from None
    return _Admitted(payload, digests, signing, claimed_at)


class _Written(NamedTuple):
    outcome: Literal["created", "recorded", "conflict", "unknown key", "changed key"]
    record: RunRecord


def _write_admitted(
    session: Session, tenant: str, admitted: list[_Admitted], actor: str
) -> list[_Written]:
    """Write admitted records of one tenant under one lock on its chain, with an entry for each.

    A record whose key the tenant already holds is not written again. It is answered as already
    recorded when its content is the same, and as a conflict when it is not; a key that comes twice
    in one call is held to the same rule. The comparison uses the key the stored digest names, and
    a digest whose key is no longer configured cannot be compared at all. A run whose content was
    erased has no digest left to compare, and a record sent again under its key is answered as
    already recorded, so an erasure cannot be undone by sending the record again. A conflict at
    commit is tried again on fresh state, as in :func:`_write`.
    """
    keys = {item.payload.source_key for item in admitted if item.payload.source_key}
    for _ in range(max(1, get_limits().write_attempts)):
        answers: list[_Written] = []
        try:
            audit.lock(session, tenant)
            held: dict[str, RunRecord] = {}
            if keys:
                held = {
                    record.source_key: record
                    for record in session.exec(
                        select(RunRecord).where(
                            RunRecord.tenant == tenant,
                            col(RunRecord.source_key).in_(keys),
                        )
                    )
                }
            for item in admitted:
                key = item.payload.source_key
                prior = held.get(key) if key else None
                if prior is not None:
                    answers.append(
                        _Written(_compared(prior.source_digest, item), prior)
                    )
                    continue
                record = to_record(item.payload)
                record.source_digest = item.digests.get(item.signing, "")
                if was_erased(item.payload):
                    record.erased_at = item.claimed_erasure or record.created_at
                session.add(record)
                audit.append(session, record, "created", actor)
                if key:
                    held[key] = record
                answers.append(_Written("created", record))
            session.commit()
        except IntegrityError:
            session.rollback()
        else:
            # A commit expires every loaded row, and a response is built from the attributes, so the
            # rows a key matched are refreshed as well as the new ones.
            for record in {
                id(answer.record): answer.record for answer in answers
            }.values():
                session.refresh(record)
            return answers
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail="another write to this tenant landed first; retry",
        headers={"Retry-After": "1"},
    )


def _compared(
    stored: str, item: _Admitted
) -> Literal["recorded", "conflict", "unknown key", "changed key"]:
    if not stored:
        return "recorded"
    key_id, _, rest = stored.partition(":")
    digest = item.digests.get(key_id)
    if digest is None:
        return "unknown key"
    if rest.partition(":")[0] != digest.split(":")[1]:
        return "changed key"
    return "recorded" if hmac.compare_digest(stored, digest) else "conflict"


def _not_written(outcome: str, key: str, stored: str) -> str:
    key_id = stored.partition(":")[0]
    if outcome == "unknown key":
        return (
            f"this record was not written: source_key {key!r} already names a record of this "
            f"tenant, and its digest was taken with the key {key_id!r}, which "
            "this service no longer has. Ask the service's operator to put that key back in "
            "SOURCE_DIGEST_KEYS, so the two can be compared."
        )
    if outcome == "changed key":
        return (
            f"this record was not written: source_key {key!r} already names a record of this "
            f"tenant, and its digest was taken with the key {key_id!r}, whose secret has changed "
            f"since then. Ask the service's operator to put the old secret back under {key_id!r} "
            "and to give the new secret an id of its own. The two records can then be compared."
        )
    return (
        f"this record was not written: source_key {key!r} already names a record of this tenant "
        "with different content. Send a new record under a new key."
    )


@router.post("", status_code=status.HTTP_201_CREATED)
def create_run(
    payload: RunRecordCreate,
    response: Response,
    session: Session = Depends(get_session),
    redactor: Redactor | None = Depends(get_redactor),
    access: Access = Depends(caller_access),
    keys: DigestKeys = Depends(get_digest_keys),
) -> RunRecord:
    """Record one agent run, transcript and provenance included.

    Tenant and code revision are required and may not be empty: a run that cannot name its
    code cannot be placed against a later change in what a field means. An outcome may only be
    supplied together with the scorer that produced it, and a citable scorer only through a token granted that scorer.
    When redaction is configured, the transcript is redacted before it is written, whatever the
    writer's own ``redaction`` field claims.

    A payload claiming an erasure in ``extra`` is accepted only when it carries none of what an
    erasure removes, which is what a replayed export of an erased run looks like; anything else
    is a run trying to skip retention while keeping its content, and is refused.

    A record whose ``source_key`` its tenant already holds is not written again. The same content
    is answered with the record already kept, status 200; different content is refused with 422.
    """
    admitted = _admit(payload, redactor, access, keys)
    (answer,) = _write_admitted(session, payload.tenant, [admitted], access.actor)
    if answer.outcome not in ("created", "recorded"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=_not_written(
                answer.outcome, payload.source_key, answer.record.source_digest
            ),
        )
    if answer.outcome == "recorded":
        response.status_code = status.HTTP_200_OK
    return answer.record


class RunBatch(BaseModel):
    """Records of one tenant, each checked on its own."""

    records: list[dict[str, Any]]


class BatchAnswer(BaseModel):
    """What the service did with one record of a batch."""

    index: int
    """The record's position in the batch, counted from 0."""
    outcome: Literal["created", "recorded", "refused"]
    """``created``, ``recorded`` when its key already names a record with the same content, or ``refused``."""
    run_id: str = ""
    """The run kept for the record: the new one, or the one its key already named."""
    reason: str = ""
    """Why a refused record was not written."""


class BatchResult(BaseModel):
    tenant: str
    created: int
    recorded: int
    refused: int
    answers: list[BatchAnswer]
    """One answer for each record, in the order the records were sent."""


def _reasons(exc: ValidationError) -> str:
    return "; ".join(
        ".".join(str(part) for part in error["loc"]) + ": " + str(error["msg"])
        if error["loc"]
        else str(error["msg"])
        for error in exc.errors()
    )


@router.post("/batch")
def create_runs(
    batch: RunBatch,
    session: Session = Depends(get_session),
    redactor: Redactor | None = Depends(get_redactor),
    access: Access = Depends(caller_access),
    keys: DigestKeys = Depends(get_digest_keys),
) -> BatchResult:
    """Record up to ``batch_max_records`` runs of one tenant, with an answer for each.

    Each record is checked and redacted as ``POST /runs`` would, before the tenant's chain is locked.
    The records that pass are then written under one lock, each with its own entry in the chain.
    A refused record does not stop the others. A record whose ``source_key`` the tenant already
    holds is answered as already recorded when its content is the same, and refused when it is not.
    """
    records = batch.records
    most = get_limits().batch_max_records
    if not 1 <= len(records) <= most:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"a batch holds from 1 to {most} records, and this one held {len(records)}",
        )
    named = [raw.get("tenant") for raw in records]
    tenant = named[0]
    if (
        not isinstance(tenant, str)
        or not tenant.strip()
        or any(other != tenant for other in named)
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="a batch holds the records of one tenant, and each record names it",
        )
    access.require(tenant)
    answers: dict[int, BatchAnswer] = {}
    admitted: list[tuple[int, _Admitted]] = []
    for index, raw in enumerate(records):
        try:
            payload = RunRecordCreate.model_validate(raw)
            admitted.append((index, _admit(payload, redactor, access, keys)))
        except ValidationError as exc:
            answers[index] = BatchAnswer(
                index=index, outcome="refused", reason=_reasons(exc)
            )
        except HTTPException as exc:
            answers[index] = BatchAnswer(
                index=index, outcome="refused", reason=str(exc.detail)
            )
    if admitted:
        written = _write_admitted(
            session, tenant, [item for _, item in admitted], access.actor
        )
        for (index, item), answer in zip(admitted, written, strict=True):
            if answer.outcome not in ("created", "recorded"):
                answers[index] = BatchAnswer(
                    index=index,
                    outcome="refused",
                    reason=_not_written(
                        answer.outcome,
                        item.payload.source_key,
                        answer.record.source_digest,
                    ),
                )
            else:
                answers[index] = BatchAnswer(
                    index=index, outcome=answer.outcome, run_id=answer.record.run_id
                )
    ordered = [answers[index] for index in range(len(records))]
    return BatchResult(
        tenant=tenant,
        created=sum(answer.outcome == "created" for answer in ordered),
        recorded=sum(answer.outcome == "recorded" for answer in ordered),
        refused=sum(answer.outcome == "refused" for answer in ordered),
        answers=ordered,
    )


class _ExportLine(BaseModel):
    run_id: str
    created_at: datetime
    labelled_at: datetime | None
    record: RunRecordCreate


@router.get("/export")
def export_tenant(
    tenant: str = Query(..., description="The tenant whose corpus is exported."),
    session: Session = Depends(get_session),
    access: Access = Depends(caller_access),
) -> StreamingResponse:
    """Everything recorded for one tenant, as newline-delimited JSON.

    The Data Act has applied since 12 September 2025: a customer of a data processing service may
    leave and take their data and digital assets with them. That is only true if there is a way
    out that does not go through us, so this exists and is one request.

    The first line is a manifest: the tenant, the time, how many records follow, and the schema
    they are instances of. A file that says how many records it should contain can be checked
    against itself; one that does not cannot be told apart from a truncated download. Each line
    after it is one run: its id, when it was recorded and labelled, and under `record` the run in
    the shape the write path accepts, so an export says which run and when, and can be replayed
    into another instance of this service, and `GET /runs/{id}/provenance` gives any single run in
    W3C PROV, OpenLineage or an RO-Crate for a reader that is not this service.
    """
    access.require(tenant)
    ids = list(
        session.exec(
            select(RunRecord.run_id)
            .where(RunRecord.tenant == tenant)
            .order_by(RunRecord.created_at)
        )
    )
    # Validate before the manifest is written: a row that no longer passes the creation rules
    # is skipped with a warning, and the count must say what actually follows, or the file
    # reads as a truncated download.
    exportable = [
        run_id
        for run_id in ids
        if (record := session.get(RunRecord, run_id)) is not None
        and payload_or_none(record) is not None
    ]
    manifest = {
        "tenant": tenant,
        "exported_at": datetime.now(UTC).isoformat(),
        "records": len(exportable),
        "format": "application/x-ndjson",
        "schema": "agentic_base.domain.outcomes.RunRecordCreate",
        "note": "one run per line after this one: run_id, created_at and labelled_at, "
        "and under record the run in the shape POST /runs accepts",
    }

    def lines() -> Iterator[str]:
        yield json.dumps(manifest) + "\n"
        for run_id in exportable:
            record = session.get(RunRecord, run_id)
            if record is None:
                continue
            payload = payload_or_none(record)
            if payload is None:
                continue
            yield (
                _ExportLine(
                    run_id=record.run_id,
                    created_at=record.created_at,
                    labelled_at=record.labelled_at,
                    record=payload,
                ).model_dump_json()
                + "\n"
            )

    return StreamingResponse(
        lines(),
        media_type="application/x-ndjson",
        headers={
            "Content-Disposition": _attachment(f"{tenant}-runs.ndjson"),
            "X-Record-Count": str(len(exportable)),
        },
    )


def _attachment(filename: str) -> str:
    """A Content-Disposition any client can read. Headers carry Latin-1, so a tenant named outside
    it used to fail the export with 500; the name travels percent-encoded under ``filename*``
    (RFC 6266), with an ASCII fallback for a client that reads only ``filename``."""
    fallback = "".join(
        c if c.isascii() and c.isalnum() or c in "._-" else "_" for c in filename
    )
    return f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(filename, safe='')}"


class IntegrityResponse(BaseModel):
    """Whether a tenant's records are as the service wrote them, and what was verified."""

    tenant: str
    intact: bool
    could_have_failed: bool
    entries_checked: int
    runs_checked: int
    head_seq: int | None
    """The chain position the service last recorded for this tenant; null when it never did."""
    first_broken_entry: int | None
    altered_runs: list[str]
    unchained_runs: list[str]
    orphaned_entries: list[str]
    """Runs the log describes whose row is gone."""
    erased_runs: list[str]
    """Runs whose personal fields the service erased: reported, not a failure."""
    summary: str


@router.get("/integrity")
def integrity(
    tenant: str = Query(..., description="The tenant whose records to verify."),
    session: Session = Depends(get_session),
    access: Access = Depends(caller_access),
) -> IntegrityResponse:
    """Recompute the tenant's audit log and compare it, both ways, against the run rows.

    Read `could_have_failed` before believing `intact`: a tenant with no runs verifies trivially.
    This detects an edit by anyone who does not rewrite the whole log, its head included; it is
    not a signature.
    """
    access.require(tenant)
    verdict = audit.verify(session, tenant)
    return IntegrityResponse(
        tenant=tenant,
        intact=verdict.intact,
        could_have_failed=verdict.could_have_failed,
        entries_checked=verdict.chain.records_checked,
        runs_checked=verdict.runs_checked,
        head_seq=verdict.head_seq,
        first_broken_entry=verdict.chain.first_broken_index,
        altered_runs=verdict.altered,
        unchained_runs=verdict.unchained,
        orphaned_entries=verdict.orphaned,
        erased_runs=verdict.erased,
        summary=verdict.summary(),
    )


@router.get("/{run_id}")
def get_run(
    run_id: str,
    session: Session = Depends(get_session),
    access: Access = Depends(caller_access),
) -> RunRecord:
    """Retrieve one run."""
    return _visible_run(session, run_id, access)


class HistoryEntry(BaseModel):
    """One change to a run, as the audit log recorded it."""

    seq: int
    """The entry's position in the tenant's chain."""
    event: str
    at: datetime
    actor: str
    """The token's grant by name or digest, ``anonymous`` under ``AUTH=none``, the command that
    ran, or empty for an entry written before the log recorded actors."""


@router.get("/{run_id}/history")
def run_history(
    run_id: str,
    session: Session = Depends(get_session),
    access: Access = Depends(caller_access),
) -> list[HistoryEntry]:
    """Every change to this run, in order: what happened, when, and who did it.

    This is the audit log's answer to "who labelled this, and when was it approved"; the
    content of each change is on the run, and whether the log has been altered since is
    `GET /runs/integrity`.
    """
    _visible_run(session, run_id, access)
    entries = session.exec(
        select(audit.AuditEntry)
        .where(audit.AuditEntry.run_id == run_id)
        .order_by(col(audit.AuditEntry.chain_seq))
    ).all()
    return [
        HistoryEntry(seq=e.chain_seq, event=e.event, at=e.at, actor=e.actor)
        for e in entries
    ]


class ProvenanceFormat(str, enum.Enum):
    PROV = "prov"
    OPENLINEAGE = "openlineage"
    ROCRATE = "rocrate"


_MEDIA_TYPE = {
    ProvenanceFormat.PROV: "application/json",
    ProvenanceFormat.OPENLINEAGE: "application/json",
    ProvenanceFormat.ROCRATE: "application/ld+json",
}


@router.get("/{run_id}/provenance")
def run_provenance(
    run_id: str,
    format: ProvenanceFormat = Query(
        ProvenanceFormat.PROV,
        description="prov: W3C PROV-JSON. openlineage: a RunEvent. rocrate: the Process Run "
        "Crate's ro-crate-metadata.json.",
    ),
    session: Session = Depends(get_session),
    access: Access = Depends(caller_access),
) -> Response:
    """One run in a provenance standard, produced by that standard's own library.

    The scorer that decided the outcome and whether its verdict may be cited travel as a
    declared extension in every format; see docs/schemas.
    """
    record = _visible_run(session, run_id, access)
    payload = payload_or_none(record)
    if payload is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"run {run_id} does not pass the rules POST /runs enforces, so no provenance "
                "can be emitted for it. Attach a label that names its scorer, then ask again."
            ),
        )
    if format is ProvenanceFormat.PROV:
        body = (
            to_prov(payload, record.run_id, record.created_at).serialize(format="json")
            or ""
        )
    elif format is ProvenanceFormat.OPENLINEAGE:
        from openlineage.client.serde import Serde

        body = Serde.to_json(to_openlineage(payload, record.run_id, record.created_at))
    else:
        with tempfile.TemporaryDirectory() as out:
            metadata = to_process_run_crate(
                payload, record.run_id, record.created_at, Path(out)
            )
            body = metadata.read_text()
    return Response(content=body, media_type=_MEDIA_TYPE[format])


@router.post("/{run_id}/approvals")
def record_approval(
    run_id: str,
    approval: Approval,
    session: Session = Depends(get_session),
    access: Access = Depends(caller_access),
    redactor: Redactor | None = Depends(get_redactor),
) -> RunRecord:
    """Record that a person approved, refused or overrode an action of this run.

    Kept beside the run rather than in a prompt log, because human oversight is a thing an
    audit asks to see, and the answer has to be who, what and when. When redaction is
    configured, the action and the note are redacted as the run's own approvals were, before
    the tenant's chain is held, and the run's redaction counts say so.
    """
    run = _visible_run(session, run_id, access)
    tenant, classification = run.tenant, run.classification
    added: dict[str, Any] | None = None
    if redactor is not None:
        original = approval
        approval, added = _redact_or_refuse(
            classification,
            redactor,
            lambda instrument: redact_approval(original, instrument),
            "approval",
        )

    def change() -> RunRecord:
        record = _current(session, run_id)
        record.approvals = [*record.approvals, approval.model_dump()]
        counts = record.extra.get("redaction")
        if added is not None and isinstance(counts, dict):
            merged = add_counts(counts, added)
            record.extra = {**record.extra, "redaction": merged}
            record.redaction = " | ".join(merged["instruments"]) or record.redaction
        return record

    return _write(session, tenant, change, "approved", access.actor)


@router.post("/{run_id}/label")
def label_run(
    run_id: str,
    update: LabelUpdate,
    session: Session = Depends(get_session),
    access: Access = Depends(caller_access),
) -> RunRecord:
    """Attach an outcome to a run.

    The source is mandatory: a label whose provenance is unknown cannot be trained on or
    cited, and a corpus that permits unattributed labels discovers this only once it is
    expensive to fix. A citable source is only accepted from a token granted that scorer, and
    a label from a citable source is only replaced by a token granted that scorer.
    """
    tenant = _visible_run(session, run_id, access).tenant
    access.require_label_source(update.label_source)

    def change() -> RunRecord:
        record = _current(session, run_id)
        # Overturning a citable verdict takes the same grant as asserting one; a diagnostic
        # label from an ungranted token used to replace a harness's result.
        access.require_label_source(record.label_source, replacing=True)
        record.resolved = update.resolved
        record.label_source = update.label_source
        record.instrument = update.instrument
        record.degraded = update.degraded
        record.labelled_at = datetime.now(UTC)
        return record

    return _write(session, tenant, change, "labelled", access.actor)


@router.get("/validity/report")
def validity_report(
    tenant: str = Query(..., description="Tenant whose runs to adjudicate."),
    item_prefix: str = Query("", description="Optional filter on the item key."),
    session: Session = Depends(get_session),
    access: Access = Depends(caller_access),
) -> ValidityResponse:
    """Adjudicate whether a contrast across this tenant's arms is sound enough to report.

    Read `could_have_flagged` before believing `sound`: a clean verdict over one arm, or over
    a set with no exclusions in it, is not evidence of anything.
    """
    access.require(tenant)
    statement = select(RunRecord).where(RunRecord.tenant == tenant)
    records = session.exec(statement).all()
    if item_prefix:
        records = [r for r in records if r.item.startswith(item_prefix)]
    return ValidityResponse.model_validate(report_as_dict(check_comparison(records)))
