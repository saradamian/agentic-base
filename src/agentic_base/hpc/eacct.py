"""Energy of Slurm jobs from EAR's ``eacct``.

EAR (Energy Aware Runtime) measures node energy per job step. On a cluster where Slurm's own
energy fields are empty, it is the source. ``eacct`` prints a whitespace-aligned table with one
row per job step: ``123-sb`` for the batch step, ``123-0`` and up for ``srun`` steps.

Columns are found by their header names, because EAR versions order them differently. A header
that lacks the step, node, duration or energy column is refused: read silently, it would make
every job look unmeasured after one renamed column. The application, the frequency and the power
columns are read when present.

The table is split on whitespace, so a value holding a space, such as an application name, would
shift the columns after it. A row is therefore read only when its columns have the expected shape:
a node count, a duration, an energy and, when the table has it, a frequency triple such as
``2.40/2.40/---``. A row that fails is dropped, and so is a row with no energy or no duration.
Dropped means not measured; it is never read as zero.

``ENERGY(J)`` is taken as EAR reports it for the step. Whether a multi-node step's figure is
the sum over its nodes has not been checked against ``eacct -l``, which lists the nodes.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass

from agentic_base.hpc.sacct import AccountingError, check_job_id

LARGEST_STEP = "eacct:largest-step"
"""The name of the rule in ``largest_step_joules``, for a record to say how its figure was made."""

_STEP, _APP, _NODES, _FREQ, _TIME, _POWER, _ENERGY = (
    "JOB-STEP",
    "APPLICATION",
    "NODES",
    "AVG/DEF/IMC(GHz)",
    "TIME(s)",
    "POWER(W)",
    "ENERGY(J)",
)
_REQUIRED = (_STEP, _NODES, _TIME, _ENERGY)
_OPTIONAL = (_APP, _FREQ, _POWER)


@dataclass(frozen=True)
class EarStep:
    """One ``eacct`` row: the energy EAR measured for one step of a job."""

    job_id: str
    step: str
    app: str
    nodes: int
    seconds: float
    joules: float
    watts: float | None = None
    """The step's mean power from the first ``POWER(W)`` column, when the table has one."""


def eacct_command(job_id: str) -> list[str]:
    """The argument list that asks ``eacct`` for the steps of one job.

    Run it with a timeout: this module runs nothing.
    """
    check_job_id(job_id)
    return ["eacct", "-j", job_id]


def _without_colour(line: str) -> str:
    """The line without terminal colour codes such as ``ESC[0m``, which ``eacct`` prints."""
    out: list[str] = []
    i = 0
    while i < len(line):
        if line.startswith("\x1b[", i):
            end = i + 2
            while end < len(line) and (line[end].isdigit() or line[end] == ";"):
                end += 1
            if end < len(line) and line[end] == "m":
                i = end + 1
                continue
        out.append(line[i])
        i += 1
    return "".join(out)


def _number(text: str) -> float | None:
    """The value as a finite float; ``None`` for ``---``, ``nan``, ``inf`` and anything else."""
    try:
        value = float(text)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def _step(values: list[str], at: dict[str, int]) -> EarStep | None:
    if len(values) <= max(at.values()):
        return None
    job_id, dash, step = values[at[_STEP]].partition("-")
    nodes = values[at[_NODES]]
    seconds = _number(values[at[_TIME]])
    joules = _number(values[at[_ENERGY]])
    if not (job_id and dash and step) or not (nodes.isascii() and nodes.isdigit()):
        return None
    if _FREQ in at and values[at[_FREQ]].count("/") != 2:
        return None
    if seconds is None or joules is None or seconds <= 0 or joules <= 0:
        return None
    return EarStep(
        job_id=job_id,
        step=step,
        app=values[at[_APP]] if _APP in at else "",
        nodes=int(nodes),
        seconds=seconds,
        joules=joules,
        watts=_number(values[at[_POWER]]) if _POWER in at else None,
    )


def _columns(header: list[str]) -> dict[str, int]:
    """Where each column this module reads sits in a ``JOB-STEP`` header line."""
    missing = [name for name in _REQUIRED if name not in header]
    if missing:
        raise AccountingError(
            f"eacct header lacks the columns {', '.join(missing)}, so no row can be read: "
            f"{' '.join(header)}"
        )
    return {
        name: header.index(name) for name in _REQUIRED + _OPTIONAL if name in header
    }


def parse_eacct(output: str) -> list[EarStep]:
    """The measured steps in ``eacct`` output, in the order printed.

    Rows before a header are skipped. A header without the columns this needs is refused.
    """
    steps: list[EarStep] = []
    at: dict[str, int] | None = None
    for raw in output.splitlines():
        values = _without_colour(raw).split()
        if not values:
            continue
        if values[0] == _STEP:
            at = _columns(values)
            continue
        if at is not None and (step := _step(values, at)) is not None:
            steps.append(step)
    return steps


def largest_step_joules(steps: Iterable[EarStep], job_id: str) -> float | None:
    """The energy of the job's largest step, or ``None`` when EAR measured none of its steps.

    The batch step covers the whole execution, so its row is normally the largest. The rows are
    never added up, because the batch step and the ``srun`` steps inside it would then be counted
    twice. If a cluster's batch row turns out not to cover its ``srun`` steps, the figure is a
    lower bound.
    """
    measured = [step.joules for step in steps if step.job_id == job_id]
    return max(measured) if measured else None
