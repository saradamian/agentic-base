"""Reading EAR's per-step energy from eacct output.

``CAPTURED`` is an ``eacct`` table captured on a cluster, with the user name, the application
names and the job ids replaced. Its columns, ``---`` placeholders and colour reset are as EAR
printed them. ``DOCUMENTED`` is constructed in the column order of EAR's published examples,
which differs from the captured one. Its values are made up.
"""

from __future__ import annotations

import re

import pytest

from agentic_base.hpc.eacct import (
    EarStep,
    eacct_command,
    largest_step_joules,
    parse_eacct,
)
from agentic_base.hpc.sacct import AccountingError

CAPTURED = (
    "     JOB-STEP AID        USER       APPLICATION      POWER(W)   NODES      AVG/DEF/IMC(GHz) TIME(s)    "
    "POWER(W)   GBS     CPI   GFLOPS/W   ENERGY(J)    G-POW (T/U)     G-FREQ   G-UTIL(G/MEM)  G-GFLOPS\n"
    "4200001-sb    0          alice      train-demo       3274.68    2          ---/---/---      345613     "
    "3274.68    ---     ---   ---        1131770816.11 --     /--      ---        ---%/---%    ---\n"
    "\x1b[0m4200002-sb    0          alice      serve-demo       100.00     1          ---/---/---      0          "
    "100.00     ---     ---   ---        0.00         --     /--      ---        ---%/---%    ---\n"
)

DOCUMENTED = (
    "JOB-STEP USER APPLICATION POLICY NODES AVG/DEF/IMC(GHz) TIME(s) POWER(W) GBS CPI ENERGY(J) "
    "GFLOPS/W IO(MBs) MPI% G-POW (T/U) G-FREQ G-UTIL(G/MEM)\n"
    "4200003-sb alice job-demo MO 1 2.57/2.60/--- 386.00 596.51 --- --- 230253 --- --- --- --- --- ---\n"
    "4200003-0 alice job-demo MO 1 2.40/2.60/2.00 348.64 617.18 12.3 0.51 215175 0.8 1.2 3.4 --- --- ---\n"
)


def test_a_step_row_is_read_from_the_captured_table() -> None:
    steps = parse_eacct(CAPTURED)

    assert steps == [
        EarStep(
            job_id="4200001",
            step="sb",
            app="train-demo",
            nodes=2,
            seconds=345613.0,
            joules=1131770816.11,
            watts=3274.68,
        )
    ]


def test_a_step_with_zero_joules_is_dropped_as_not_measured() -> None:
    assert largest_step_joules(parse_eacct(CAPTURED), "4200002") is None


def test_columns_are_found_by_name_in_the_documented_order() -> None:
    steps = parse_eacct(DOCUMENTED)

    assert [(s.step, s.seconds, s.joules) for s in steps] == [
        ("sb", 386.0, 230253.0),
        ("0", 348.64, 215175.0),
    ]


def test_an_application_name_with_a_space_drops_the_row_rather_than_shift_it() -> None:
    """With an integer power value, the shifted row still has a whole number where NODES is
    expected. Only the frequency column's shape tells the shift apart."""
    row = CAPTURED.splitlines()[1].replace("3274.68 ", "3274    ")
    spaced = row.replace("train-demo", "train demo")
    header = CAPTURED.splitlines()[0]

    assert parse_eacct(f"{header}\n{row}")[0].joules == 1131770816.11
    assert parse_eacct(f"{header}\n{spaced}") == []


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("1131770816.11", "nan"),
        ("1131770816.11", "inf"),
        ("1131770816.11", "---"),
        ("345613 ", "-1 "),
        (" 2          ---/---/---", " two        ---/---/---"),
        ("4200001-sb", "4200001sb"),
    ],
)
def test_a_row_whose_values_do_not_have_the_column_shapes_is_dropped(
    old: str, new: str
) -> None:
    header, row = CAPTURED.splitlines()[:2]

    assert parse_eacct(f"{header}\n{row.replace(old, new, 1)}") == []


def test_a_row_shorter_than_the_header_is_dropped() -> None:
    header, row = CAPTURED.splitlines()[:2]

    assert parse_eacct(f"{header}\n{row.split('1131770816.11')[0]}") == []


def test_colour_codes_do_not_hide_a_row() -> None:
    coloured = CAPTURED.replace("4200001-sb", "\x1b[1;31m4200001-sb\x1b[0m")

    assert largest_step_joules(parse_eacct(coloured), "4200001") == 1131770816.11


def test_rows_before_a_header_and_output_without_a_table_are_ignored() -> None:
    assert parse_eacct(CAPTURED.splitlines()[1]) == []
    assert parse_eacct("No jobs found\n") == []


@pytest.mark.parametrize("column", ["ENERGY(J)", "TIME(s)", "NODES"])
def test_a_header_without_a_column_the_record_needs_is_refused_not_read_as_unmeasured(
    column: str,
) -> None:
    renamed = CAPTURED.replace(column, column.lower(), 1)

    with pytest.raises(AccountingError, match=f"lacks the columns {re.escape(column)}"):
        parse_eacct(renamed)


def test_a_table_without_the_optional_columns_is_still_read() -> None:
    header = "JOB-STEP USER POLICY NODES AVG/IMC(GHz) TIME(s) GBS CPI ENERGY(J)"
    row = "4200005-sb alice MO 1 2.57/--- 386.00 --- --- 230253"

    assert parse_eacct(f"{header}\n{row}") == [
        EarStep("4200005", "sb", "", 1, 386.0, 230253.0, None)
    ]


def test_the_largest_step_is_taken_and_steps_are_never_added() -> None:
    """A batch step of 1.08 MJ and two srun steps of 3 MJ each give 3 MJ: if the batch row does
    not cover the srun steps, the figure is a lower bound, and never a double count."""
    steps = [
        EarStep("4200001", "sb", "demo", 1, 3600.0, 1_080_000.0),
        EarStep("4200001", "0", "demo", 1, 1500.0, 3_000_000.0),
        EarStep("4200001", "1", "demo", 1, 1500.0, 3_000_000.0),
        EarStep("4200009", "sb", "other", 1, 3600.0, 9_000_000.0),
    ]

    assert largest_step_joules(steps, "4200001") == 3_000_000.0


def test_a_job_absent_from_the_output_is_not_measured() -> None:
    assert largest_step_joules(parse_eacct(CAPTURED), "4200999") is None


def test_the_command_asks_for_one_job_and_refuses_an_array_task() -> None:
    assert eacct_command("4200001") == ["eacct", "-j", "4200001"]
    with pytest.raises(AccountingError, match="not a plain job id"):
        eacct_command("4200001_4")
