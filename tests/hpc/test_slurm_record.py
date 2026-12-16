"""A finished Slurm job as a run record.

The job is built directly, not parsed, so these tests hold the mapping and nothing else. The
user, account, cluster and node names are made up.
"""

from __future__ import annotations

import json
import math
from dataclasses import replace

import pytest
from pydantic import ValidationError

from agentic_base.domain.outcomes import (
    DataClass,
    IsolationTier,
    RunRecordCreate,
    RunStatus,
)
from agentic_base.hpc.eacct import LARGEST_STEP
from agentic_base.hpc.sacct import SlurmJob
from agentic_base.hpc.slurm_record import (
    NOT_MEASURED,
    NeverStartedError,
    NoRecordError,
    NotFinishedError,
    RanElsewhereError,
    state_name,
    to_run_record,
)

JOB = SlurmJob(
    job_id="4200001",
    name="train-demo",
    user="alice",
    account="proj-demo",
    cluster="demo-cluster",
    partition="gpu_a100",
    state="COMPLETED",
    exit_code="0:0",
    submit="1796119092",
    start="1796119200",
    end="1796122800",
    elapsed_s=3600,
    nodes=1,
    node_list="node012",
    alloc_tres={"cpu": "72", "gres/gpu:a100": "4", "gres/gpu": "4", "mem": "480G"},
    comment="free text the user wrote",
)


def record(job: SlurmJob = JOB, **kwargs: object) -> RunRecordCreate:
    """The record of ``job`` for a caller that names the tenant and revision, and no person."""
    kwargs.setdefault("tenant", "tenant-demo")
    kwargs.setdefault("code_revision", "3f2a91c")
    kwargs.setdefault("principal", "")
    return to_run_record(job, **kwargs)  # type: ignore[arg-type]


def test_a_completed_job_becomes_a_completed_record_keyed_by_cluster_and_job() -> None:
    made = record(joules=3.6e6)

    assert (made.status, made.failure_kind) == (RunStatus.COMPLETED, "")
    assert made.source_key == "slurm:demo-cluster:4200001:1796119092"
    assert (made.elapsed_ms, made.joules) == (3_600_000.0, 3.6e6)
    assert (made.tenant, made.code_revision) == ("tenant-demo", "3f2a91c")


def test_the_same_job_sent_twice_has_the_same_source_key() -> None:
    assert record().source_key == record(joules=1.0).source_key


def test_a_job_id_that_slurm_reused_for_a_later_job_gets_another_source_key() -> None:
    later = replace(JOB, submit="1811836800")

    assert record(later).source_key != record().source_key


@pytest.mark.parametrize(
    "submit",
    [
        "",
        "None",
        "Unknown",
        "2026-12-01T09:58:12",
        "09:58:12",
        "Mon 09:58",
        "0",
        "9" * 14,
    ],
)
def test_a_submit_time_not_in_epoch_seconds_gets_no_record_because_its_zone_is_unknown(
    submit: str,
) -> None:
    with pytest.raises(NoRecordError, match="not in epoch seconds"):
        record(replace(JOB, submit=submit))


def test_a_job_cancelled_before_any_node_was_allocated_gets_no_record() -> None:
    pending = replace(
        JOB,
        state="CANCELLED by 1000",
        elapsed_s=0,
        node_list="None assigned",
        start="None",
    )

    with pytest.raises(NeverStartedError, match="before any node was allocated"):
        record(pending)


def test_a_job_that_ran_for_less_than_a_second_on_a_node_gets_a_record() -> None:
    assert record(replace(JOB, elapsed_s=0)).elapsed_ms == 0.0


@pytest.mark.parametrize(
    ("state", "status", "kind"),
    [
        ("FAILED", RunStatus.FAILED, "nonzero_exit"),
        ("OUT_OF_MEMORY", RunStatus.FAILED, "out_of_memory"),
        ("SPECIAL_EXIT", RunStatus.FAILED, "special_exit"),
        ("TIMEOUT", RunStatus.TIMEOUT, "time_limit"),
        ("DEADLINE", RunStatus.TIMEOUT, "deadline"),
        ("CANCELLED", RunStatus.CANCELLED, "cancelled"),
        ("CANCELLED by 1000", RunStatus.CANCELLED, "cancelled"),
        ("CANCELLED+", RunStatus.CANCELLED, "cancelled"),
        ("NODE_FAIL", RunStatus.INFRASTRUCTURE_ERROR, "node_fail"),
        ("BOOT_FAIL", RunStatus.INFRASTRUCTURE_ERROR, "boot_fail"),
        ("PREEMPTED", RunStatus.CANCELLED, "preempted"),
    ],
)
def test_a_final_slurm_state_sets_the_status_and_failure_kind(
    state: str, status: RunStatus, kind: str
) -> None:
    made = record(replace(JOB, state=state, exit_code="1:0"))

    assert (made.status, made.failure_kind) == (status, kind)


@pytest.mark.parametrize(
    "state",
    ["RUNNING", "PENDING", "COMPLETING", "REQUEUED", "RESIZING", "SUSPENDED", ""],
)
def test_a_job_without_a_final_state_gets_no_record(state: str) -> None:
    with pytest.raises(NotFinishedError, match="not a final state"):
        record(replace(JOB, state=state))


def test_a_revoked_job_gets_no_record_because_it_ran_on_another_cluster() -> None:
    with pytest.raises(RanElsewhereError, match="another cluster"):
        record(replace(JOB, state="REVOKED"))


def test_the_state_name_drops_the_uid_and_the_plus_slurm_appends() -> None:
    assert [state_name(s) for s in ("CANCELLED by 1000", "CANCELLED+", "", "  ")] == [
        "CANCELLED",
        "CANCELLED",
        "",
        "",
    ]


def test_unmeasured_energy_is_zero_joules_marked_as_not_measured() -> None:
    made = record(joules=None)

    assert made.joules == 0.0
    assert made.extra["slurm"]["energy_source"] == NOT_MEASURED


def test_measured_energy_names_the_rule_that_made_the_figure() -> None:
    assert record(joules=1.0).extra["slurm"]["energy_source"] == LARGEST_STEP
    assert (
        record(joules=1.0, energy_source="site-meter").extra["slurm"]["energy_source"]
        == "site-meter"
    )


@pytest.mark.parametrize("joules", [0.0, -1.0, math.nan, math.inf])
def test_an_energy_figure_that_is_not_a_positive_finite_number_is_refused(
    joules: float,
) -> None:
    with pytest.raises(ValueError, match="joules must be"):
        record(joules=joules)


@pytest.mark.parametrize(
    ("tenant", "code_revision", "field"),
    [
        ("", "3f2a91c", "tenant"),
        ("  ", "3f2a91c", "tenant"),
        ("tenant-demo", "", "code_revision"),
        ("tenant-demo", "  ", "code_revision"),
    ],
)
def test_an_empty_tenant_or_code_revision_gets_no_record(
    tenant: str, code_revision: str, field: str
) -> None:
    with pytest.raises(NoRecordError, match=f"{field} is empty"):
        to_run_record(JOB, tenant=tenant, code_revision=code_revision, principal="")


def test_a_job_that_names_no_cluster_gets_no_record() -> None:
    with pytest.raises(NoRecordError, match="names no cluster"):
        record(replace(JOB, cluster=""))


def test_the_login_name_is_not_filled_in_as_the_principal() -> None:
    made = record()

    assert made.principal == ""
    assert "alice" not in made.model_dump_json()


def test_the_principal_the_caller_names_is_the_only_place_a_person_appears() -> None:
    made = record(principal="person-demo")
    rest = json.loads(made.model_dump_json())
    rest.pop("principal")

    assert made.principal == "person-demo"
    assert "person-demo" not in json.dumps(rest)


def test_the_job_name_and_comment_are_left_out_because_an_erasure_keeps_item_and_extra() -> (
    None
):
    made = record()

    assert made.item == ""
    assert "train-demo" not in made.model_dump_json()
    assert "free text" not in made.model_dump_json()


def test_the_uid_of_whoever_cancelled_the_job_is_left_out() -> None:
    made = record(replace(JOB, state="CANCELLED by 31337"))

    assert made.extra["slurm"]["state"] == "CANCELLED"
    assert "31337" not in made.model_dump_json()


def test_the_allocation_and_the_times_in_utc_are_kept_with_the_record() -> None:
    slurm = record().extra["slurm"]

    assert (slurm["partition"], slurm["nodes"], slurm["node_list"]) == (
        "gpu_a100",
        1,
        "node012",
    )
    assert (slurm["gpus"], slurm["gpu_type"], slurm["alloc_tres"]["mem"]) == (
        4,
        "a100",
        "480G",
    )
    assert (slurm["submit"], slurm["start"], slurm["end"]) == (
        "2026-12-01T09:58:12+00:00",
        "2026-12-01T10:00:00+00:00",
        "2026-12-01T11:00:00+00:00",
    )


@pytest.mark.parametrize("end", ["Unknown", "None", "0", "9" * 14, "9" * 5000])
def test_an_end_that_holds_no_time_is_kept_empty(end: str) -> None:
    assert record(replace(JOB, end=end)).extra["slurm"]["end"] == ""


def test_a_submit_time_with_a_leading_zero_gives_the_same_source_key() -> None:
    assert record(replace(JOB, submit="01796119092")).source_key == record().source_key


def test_the_slurm_account_is_left_out_because_a_default_account_can_name_a_person() -> (
    None
):
    made = record(replace(JOB, account="alice"))

    assert "account" not in made.extra["slurm"]
    assert "alice" not in made.model_dump_json()


def test_the_record_does_not_share_its_dictionaries_with_the_caller() -> None:
    versions = {"image": "sha256:ab12"}
    made = record(component_versions=versions)
    versions["image"] = "changed"
    made.extra["slurm"]["alloc_tres"]["cpu"] = "1"

    assert made.component_versions == {"image": "sha256:ab12"}
    assert JOB.alloc_tres["cpu"] == "72"


def test_personal_data_on_the_community_tier_is_refused_by_the_record_model() -> None:
    with pytest.raises(ValidationError, match="community isolation tier"):
        record(
            classification=DataClass.PERSONAL, isolation_tier=IsolationTier.COMMUNITY
        )
