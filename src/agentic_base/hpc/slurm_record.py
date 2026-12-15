"""A finished Slurm job as a run record.

``to_run_record`` turns the accounting row of a job, and optionally the energy EAR measured for
it, into a ``RunRecordCreate``. Every rule of that model applies. What the record cannot say yet,
it says in ``extra["slurm"]``: the allocation, the raw state, and how the energy figure was made.

The job name is not copied into the record. It is free text and can name a person, while ``item``
and ``extra`` survive an erasure. The uid that Slurm appends to ``CANCELLED by <uid>`` is dropped
for the same reason, and so is the Slurm account: on a site that gives each user a default account
named after their login, the account names a person.

A record says that a run happened. A job revoked because a sibling ran on another cluster, and a
job that ended before it was given any node, get none.

Which tenant a job belongs to, which code revision it ran and which person it acted for are the
caller's decisions. The Slurm account and login name are not always the platform's tenant and the
federation's name for a person, so none of the three is filled in from the job.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime

from agentic_base.domain.outcomes import (
    DataClass,
    IsolationTier,
    RunRecordCreate,
    RunStatus,
)
from agentic_base.hpc.eacct import LARGEST_STEP
from agentic_base.hpc.sacct import SlurmJob

NOT_MEASURED = "none"
"""``extra["slurm"]["energy_source"]`` when no energy figure was given. ``joules`` is then 0.0,
which means not measured: no job draws no energy."""

FINAL_STATES: dict[str, tuple[RunStatus, str]] = {
    "COMPLETED": (RunStatus.COMPLETED, ""),
    "FAILED": (RunStatus.FAILED, "nonzero_exit"),
    "OUT_OF_MEMORY": (RunStatus.FAILED, "out_of_memory"),
    "SPECIAL_EXIT": (RunStatus.FAILED, "special_exit"),
    "TIMEOUT": (RunStatus.TIMEOUT, "time_limit"),
    "DEADLINE": (RunStatus.TIMEOUT, "deadline"),
    "CANCELLED": (RunStatus.CANCELLED, "cancelled"),
    "NODE_FAIL": (RunStatus.INFRASTRUCTURE_ERROR, "node_fail"),
    "BOOT_FAIL": (RunStatus.INFRASTRUCTURE_ERROR, "boot_fail"),
    "PREEMPTED": (RunStatus.CANCELLED, "preempted"),
}
"""Slurm's final job states, each with the record's status and failure kind. ``REVOKED`` is
final too, and gets no record: see ``RanElsewhereError``.

A preempted job ends ``PREEMPTED`` only where it is cancelled rather than requeued. Nothing broke,
the scheduler gave its nodes to another job, so it is cancelled and not an infrastructure error.
Both statuses are excluded from a comparison alike."""

_REVOKED = "REVOKED"


class NoRecordError(ValueError):
    """The job gets no record. The message says why."""


class NotFinishedError(NoRecordError):
    """The job has no final state yet."""


class RanElsewhereError(NoRecordError):
    """The job was revoked on this cluster because a sibling ran on another cluster of a
    federation. No run happened here."""


class NeverStartedError(NoRecordError):
    """The job reached a final state, typically cancelled, before any node was allocated to it."""


_NO_NODES = ("", "None assigned")


def _epoch(text: str) -> int | None:
    """Seconds since the epoch as ``sacct`` printed them. ``None`` for any other text, for zero,
    which is Slurm's own value for no time, and for a number too large to be a date."""
    if not (text.isascii() and text.isdigit()):
        return None
    try:
        seconds = int(text)
        datetime.fromtimestamp(seconds, tz=UTC)
    except (OverflowError, OSError, ValueError):
        return None
    return seconds or None


def _utc(text: str) -> str:
    """An epoch-seconds time from ``sacct`` in ISO 8601 UTC; empty when it holds no such time."""
    seconds = _epoch(text)
    if seconds is None:
        return ""
    return datetime.fromtimestamp(seconds, tz=UTC).isoformat()


def state_name(state: str) -> str:
    """``CANCELLED`` for ``CANCELLED by 1000`` or ``CANCELLED+``."""
    words = state.split()
    return words[0].rstrip("+") if words else ""


def status_of(state: str) -> tuple[RunStatus, str]:
    """The record's status and failure kind for a Slurm job state."""
    name = state_name(state)
    if name == _REVOKED:
        raise RanElsewhereError(
            "job state REVOKED: the job ran on another cluster of the federation, "
            "so no run happened here"
        )
    if name not in FINAL_STATES:
        raise NotFinishedError(f"job state {state!r} is not a final state")
    return FINAL_STATES[name]


def to_run_record(
    job: SlurmJob,
    *,
    tenant: str,
    code_revision: str,
    principal: str,
    joules: float | None = None,
    energy_source: str = LARGEST_STEP,
    classification: DataClass = DataClass.UNCLASSIFIED,
    isolation_tier: IsolationTier = IsolationTier.UNSPECIFIED,
    component_versions: dict[str, str] | None = None,
) -> RunRecordCreate:
    """The run record of a finished job.

    ``source_key`` is ``slurm:<cluster>:<job id>:<submit time>``, so sending the same job twice
    records it once. The submit time is there because Slurm reuses ids, after ``MaxJobId`` or a
    reset, and its accounting database tells two jobs apart by the id and the submit time. It is
    in epoch seconds, as ``sacct_command`` asks for them, because a local time would give one job
    a different key under each time zone; a job read without them gets no record. The times in
    ``extra`` are in UTC.

    ``principal`` may be empty, which the record model reads as a service identity.
    ``joules`` is ``None`` when the job's energy was not measured; ``energy_source`` names how a
    given figure was made.
    """
    status, failure_kind = status_of(job.state)
    if job.elapsed_s == 0 and job.node_list in _NO_NODES:
        raise NeverStartedError(
            f"job {job.job_id} ended {state_name(job.state)} before any node was allocated, "
            "so no run happened"
        )
    for name, value in (("tenant", tenant), ("code_revision", code_revision)):
        if not value.strip():
            raise NoRecordError(f"job {job.job_id}: {name} is empty")
    if not job.cluster:
        raise NoRecordError(
            f"job {job.job_id} names no cluster, so its source key would not be unique"
        )
    submitted = _epoch(job.submit)
    if submitted is None:
        raise NoRecordError(
            f"job {job.job_id}: the submit time {job.submit!r} is not in epoch seconds, so the "
            "source key would depend on the time zone sacct ran in; read the job with "
            "sacct_command, which asks for them"
        )
    if joules is not None and not (math.isfinite(joules) and joules > 0):
        raise ValueError(
            f"joules must be a positive finite number, or None for not measured, got {joules}"
        )
    return RunRecordCreate(
        tenant=tenant,
        code_revision=code_revision,
        component_versions=dict(component_versions or {}),
        source_key=f"slurm:{job.cluster}:{job.job_id}:{submitted}",
        principal=principal,
        classification=classification,
        isolation_tier=isolation_tier,
        status=status,
        failure_kind=failure_kind,
        joules=joules or 0.0,
        elapsed_ms=job.elapsed_s * 1000.0,
        extra={
            "slurm": {
                "job_id": job.job_id,
                "cluster": job.cluster,
                "partition": job.partition,
                "state": state_name(job.state),
                "exit_code": job.exit_code,
                "submit": _utc(job.submit),
                "start": _utc(job.start),
                "end": _utc(job.end),
                "nodes": job.nodes,
                "node_list": job.node_list,
                "gpus": job.gpus,
                "gpu_type": job.gpu_type,
                "alloc_tres": dict(job.alloc_tres),
                "energy_source": NOT_MEASURED if joules is None else energy_source,
            }
        },
    )
