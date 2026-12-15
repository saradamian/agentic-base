"""One finished Slurm job, read from ``sacct``.

The caller runs ``sacct_command(job_id)``, locally or over a connection it owns, and passes the
output to ``parse_sacct``. Columns are looked up by name in the header, so a site that adds or
reorders columns does not break the parser.

``sacct`` does not escape its delimiter inside a field, and a job name or a comment is free text.
So the command asks for the ASCII unit separator, which free text does not hold, and the parser
refuses a row whose field count differs from the header's rather than read shifted columns. Saved
output with the default ``|`` delimiter is still read, under the same refusal.

A job that was resized has a ``RESIZING`` row beside its final one, and ``sacct`` shows it by
default; that row is skipped. Any other second row for the job, as ``sacct --duplicates`` prints for
a requeued job or a reused id, is refused rather than guessed between.

``sacct`` prints times without a zone, in the time zone of the process that runs it, so the
same job read from a shell and from a container in another zone would show two submit times. ``sacct_command`` therefore asks
for epoch seconds through ``SLURM_TIME_FORMAT``. Output saved without it still parses, and its
times are kept as printed.

Array tasks and the components of a heterogeneous job are out of scope: their ids are refused.

This module runs nothing. Whoever runs ``sacct_command`` sets the timeout.
"""

from __future__ import annotations

from dataclasses import dataclass, field

FIELDS = (
    "JobID",
    "JobName",
    "User",
    "Account",
    "Cluster",
    "Partition",
    "State",
    "ExitCode",
    "Submit",
    "Start",
    "End",
    "ElapsedRaw",
    "NNodes",
    "NodeList",
    "AllocTRES",
    "Comment",
)
"""The columns ``sacct_command`` asks for and ``parse_sacct`` requires."""

SEPARATOR = "\x1f"
"""The delimiter ``sacct_command`` asks for: the ASCII unit separator."""

TIME_FORMAT = "%s"
"""The ``strftime`` format ``sacct_command`` asks for: seconds since the epoch, which carry no
zone."""

PIPE = "|"
"""The delimiter of plain ``sacct --parsable2`` output, which saved files may have."""


class AccountingError(ValueError):
    """The output does not describe the job that was asked for."""


@dataclass(frozen=True)
class SlurmJob:
    """The accounting row of one job. Step rows such as ``123.batch`` are not part of it.

    ``user`` and ``name`` are as the user's account and the user wrote them: a login name and
    free text. Treat both as personal data.
    """

    job_id: str
    name: str
    user: str
    account: str
    cluster: str
    partition: str
    state: str
    exit_code: str
    submit: str
    start: str
    end: str
    elapsed_s: int
    nodes: int
    node_list: str
    alloc_tres: dict[str, str] = field(default_factory=dict)
    comment: str = ""

    @property
    def gpus(self) -> int:
        """GPUs allocated to the job: ``gres/gpu`` in ``AllocTRES``, or, where a site lists
        only typed entries such as ``gres/gpu:a100``, their sum."""
        if "gres/gpu" in self.alloc_tres:
            return _whole("gres/gpu", self.alloc_tres["gres/gpu"], self.job_id)
        return sum(
            _whole(key, value, self.job_id)
            for key, value in self.alloc_tres.items()
            if key.startswith("gres/gpu:")
        )

    @property
    def gpu_type(self) -> str:
        """The GPU types the site names as ``gres/gpu:<type>``, sorted and joined with commas,
        such as ``a100,h100`` for a job given both; empty when none is named."""
        return ",".join(
            sorted(
                key.removeprefix("gres/gpu:")
                for key in self.alloc_tres
                if key.startswith("gres/gpu:")
            )
        )


def check_job_id(job_id: str) -> None:
    """Refuse anything but a plain job id, such as an array task ``123_4`` or ``123+0``."""
    if not (job_id.isascii() and job_id.isdigit()):
        raise AccountingError(
            f"not a plain job id: {job_id!r} (array tasks such as 123_4 and components of a "
            "heterogeneous job such as 123+0 are not handled)"
        )


def sacct_command(job_id: str) -> list[str]:
    """The argument list that asks ``sacct`` for one job in the form ``parse_sacct`` reads.

    It starts with ``env SLURM_TIME_FORMAT=%s``, so the times come back as epoch seconds over
    a remote shell too, where a local environment variable would not reach. Run it with a
    timeout: ``sacct`` waits on the accounting daemon, which can hang.
    """
    check_job_id(job_id)
    return [
        "env",
        f"SLURM_TIME_FORMAT={TIME_FORMAT}",
        "sacct",
        "-j",
        job_id,
        "--parsable2",
        f"--delimiter={SEPARATOR}",
        f"--format={','.join(FIELDS)}",
    ]


def parse_tres(text: str) -> dict[str, str]:
    """``cpu=72,gres/gpu=4,mem=480G`` as a mapping. Entries without ``=`` are dropped."""
    out: dict[str, str] = {}
    for part in text.split(","):
        key, sep, value = part.partition("=")
        if sep and key.strip():
            out[key.strip()] = value.strip()
    return out


def _whole(name: str, text: str, job_id: str) -> int:
    """A count from the output, refused rather than read as zero when it is not a number."""
    if not (text.isascii() and text.isdigit()):
        raise AccountingError(f"job {job_id}: {name} is {text!r}, not a whole number")
    return int(text)


def _is_resizing(state: str) -> bool:
    words = state.split()
    return bool(words) and words[0].rstrip("+") == "RESIZING"


def parse_sacct(output: str, job_id: str) -> SlurmJob:
    """The job's own row from ``sacct --parsable2`` output that still has its header line.

    Fields are split on ``SEPARATOR`` when the header holds it, and on ``|`` otherwise.
    """
    check_job_id(job_id)
    lines = [line for line in output.splitlines() if line.strip()]
    if len(lines) < 2:
        raise AccountingError(f"sacct returned no rows for job {job_id}")
    delimiter = SEPARATOR if SEPARATOR in lines[0] else PIPE
    header = lines[0].split(delimiter)
    missing = [name for name in FIELDS if name not in header]
    if missing:
        raise AccountingError(f"sacct output lacks the columns {', '.join(missing)}")
    id_at = header.index("JobID")
    rows: list[dict[str, str]] = []
    for line in lines[1:]:
        values = line.split(delimiter)
        if len(values) <= id_at or values[id_at] != job_id:
            continue  # a step such as 123.batch, or another job
        if len(values) != len(header):
            raise AccountingError(
                f"the sacct row of job {job_id} has {len(values)} fields and the header has "
                f"{len(header)}: a field holds the delimiter, so the columns cannot be trusted"
            )
        row = dict(zip(header, values, strict=True))
        if not _is_resizing(row["State"]):
            rows.append(row)
    if len(rows) > 1:
        raise AccountingError(
            f"sacct output has {len(rows)} rows for job {job_id}: a requeued job or a reused "
            "id, and which one is meant cannot be told from the id alone"
        )
    if rows:
        row = rows[0]
        return SlurmJob(
            job_id=job_id,
            name=row["JobName"],
            user=row["User"],
            account=row["Account"],
            cluster=row["Cluster"],
            partition=row["Partition"],
            state=row["State"],
            exit_code=row["ExitCode"],
            submit=row["Submit"],
            start=row["Start"],
            end=row["End"],
            elapsed_s=_whole("ElapsedRaw", row["ElapsedRaw"], job_id),
            nodes=_whole("NNodes", row["NNodes"], job_id),
            node_list=row["NodeList"],
            alloc_tres=parse_tres(row["AllocTRES"]),
            comment=row["Comment"],
        )
    raise AccountingError(f"sacct output has no row for job {job_id}")
