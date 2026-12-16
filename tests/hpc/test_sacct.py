"""Reading one job's accounting row from sacct output.

The sample is constructed from the field formats in the sacct manual, not captured from a
cluster. The user, account and node names are made up.
"""

from __future__ import annotations

import pytest

from agentic_base.hpc.sacct import (
    FIELDS,
    SEPARATOR,
    AccountingError,
    parse_sacct,
    parse_tres,
    sacct_command,
)

HEADER = "|".join(FIELDS)
TRES = "billing=72,cpu=72,gres/gpu:a100=4,gres/gpu=4,mem=480G,node=1"


def sacct(job_id: str = "4200001", state: str = "COMPLETED", comment: str = "") -> str:
    """One job with its batch and extern steps, as ``sacct --parsable2`` prints them."""
    rows = [
        f"{job_id}|train-demo|alice|proj-demo|demo-cluster|gpu_a100|{state}|0:0|"
        f"1796119092|1796119200|1796122800|3600|1|node012|{TRES}|{comment}",
        f"{job_id}.batch|batch||proj-demo|demo-cluster||COMPLETED|0:0|"
        "1796119092|1796119200|1796122800|3600|1|node012|cpu=72,mem=480G,node=1|",
        f"{job_id}.extern|extern||proj-demo|demo-cluster||COMPLETED|0:0|"
        f"1796119092|1796119200|1796122800|3600|1|node012|{TRES}|",
    ]
    return "\n".join([HEADER, *rows]) + "\n"


def test_the_job_row_is_read_and_its_step_rows_are_not() -> None:
    job = parse_sacct(sacct(), "4200001")

    assert (job.name, job.user, job.account, job.cluster) == (
        "train-demo",
        "alice",
        "proj-demo",
        "demo-cluster",
    )
    assert (job.state, job.exit_code, job.elapsed_s, job.nodes) == (
        "COMPLETED",
        "0:0",
        3600,
        1,
    )


def test_columns_are_found_by_name_when_a_site_reorders_them() -> None:
    names = HEADER.split("|")
    values = sacct().splitlines()[1].split("|")
    order = list(reversed(range(len(names))))
    shuffled = (
        "|".join(names[i] for i in order) + "\n" + "|".join(values[i] for i in order)
    )

    job = parse_sacct(shuffled, "4200001")

    assert (job.partition, job.node_list, job.state) == (
        "gpu_a100",
        "node012",
        "COMPLETED",
    )


def test_gpu_count_and_type_come_from_alloc_tres() -> None:
    job = parse_sacct(sacct(), "4200001")

    assert (job.gpus, job.gpu_type) == (4, "a100")


def test_gpus_are_summed_from_typed_entries_when_the_site_lists_no_plain_count() -> (
    None
):
    job = parse_sacct(sacct().replace("gres/gpu=4,", "gres/gpu:h100=2,", 1), "4200001")

    assert job.gpus == 6


def test_the_submit_time_is_read() -> None:
    assert parse_sacct(sacct(), "4200001").submit == "1796119092"


@pytest.mark.parametrize(
    ("name", "counts"),
    [("ElapsedRaw", "||1|node012|billing"), ("NNodes", "|3600|one|node012|billing")],
)
def test_a_count_that_is_not_a_number_is_refused_rather_than_read_as_zero(
    name: str, counts: str
) -> None:
    output = sacct().replace("|3600|1|node012|billing", counts, 1)

    with pytest.raises(AccountingError, match=f"{name} is .* not a whole number"):
        parse_sacct(output, "4200001")


def test_a_resizing_row_beside_the_final_one_is_skipped() -> None:
    lines = sacct().splitlines()
    resizing = lines[1].replace("|COMPLETED|", "|RESIZING|", 1)
    output = "\n".join([lines[0], resizing, *lines[1:]])

    assert parse_sacct(output, "4200001").state == "COMPLETED"


def test_two_rows_for_the_job_are_refused_rather_than_guessed_between() -> None:
    lines = sacct().splitlines()
    earlier = lines[1].replace("|COMPLETED|", "|NODE_FAIL|", 1)
    output = "\n".join([lines[0], earlier, *lines[1:]])

    with pytest.raises(AccountingError, match="2 rows for job 4200001"):
        parse_sacct(output, "4200001")


def test_a_job_given_two_gpu_types_names_both() -> None:
    tres = sacct().replace(
        "gres/gpu:a100=4,gres/gpu=4,", "gres/gpu:h100=2,gres/gpu:a100=2,", 1
    )

    assert (
        parse_sacct(tres, "4200001").gpus,
        parse_sacct(tres, "4200001").gpu_type,
    ) == (
        4,
        "a100,h100",
    )


def test_a_job_without_gpus_has_zero_gpus_and_no_type() -> None:
    job = parse_sacct(sacct().replace("gres/gpu:a100=4,gres/gpu=4,", ""), "4200001")

    assert (job.gpus, job.gpu_type) == (0, "")


def test_a_missing_column_is_refused_and_named() -> None:
    with pytest.raises(AccountingError, match="Account"):
        parse_sacct(sacct().replace("|Account|", "|Acct|"), "4200001")


def test_output_without_the_job_is_refused() -> None:
    with pytest.raises(AccountingError, match="no row for job 999"):
        parse_sacct(sacct(), "999")


def test_empty_output_is_refused() -> None:
    with pytest.raises(AccountingError, match="no rows"):
        parse_sacct("", "4200001")


def test_a_tres_entry_without_a_value_is_dropped() -> None:
    assert parse_tres("cpu=4,broken,mem=8G") == {"cpu": "4", "mem": "8G"}


def test_a_job_row_with_the_delimiter_in_its_name_is_refused_rather_than_shifted() -> (
    None
):
    shifted = sacct().replace("|train-demo|", "|train|v2|", 1)

    with pytest.raises(AccountingError, match="a field holds the delimiter"):
        parse_sacct(shifted, "4200001")


def test_a_step_row_with_the_delimiter_in_its_name_does_not_refuse_the_job() -> None:
    odd_step = sacct().replace(".batch|batch|", ".batch|ba|tch|", 1)

    assert parse_sacct(odd_step, "4200001").state == "COMPLETED"


def test_a_pipe_in_the_job_name_is_kept_when_fields_use_the_unit_separator() -> None:
    separated = sacct().replace("|", SEPARATOR).replace("train-demo", "train|v2", 1)

    job = parse_sacct(separated, "4200001")

    assert (job.name, job.user, job.state) == ("train|v2", "alice", "COMPLETED")


@pytest.mark.parametrize("job_id", ["4200001_4", "4200001+0", "4200001.batch", ""])
def test_an_array_task_or_heterogeneous_component_is_refused(job_id: str) -> None:
    with pytest.raises(AccountingError, match="not a plain job id"):
        parse_sacct(sacct(job_id=job_id), job_id)


def test_the_command_asks_for_the_unit_separator_and_every_field_the_parser_needs() -> (
    None
):
    command = sacct_command("4200001")

    assert command[:5] == ["env", "SLURM_TIME_FORMAT=%s", "sacct", "-j", "4200001"]
    assert f"--delimiter={SEPARATOR}" in command
    assert f"--format={','.join(FIELDS)}" in command


def test_the_command_refuses_an_array_task_id() -> None:
    with pytest.raises(AccountingError, match="not a plain job id"):
        sacct_command("4200001_4")
