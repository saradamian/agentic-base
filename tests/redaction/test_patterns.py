"""The pattern layer: what it finds, what it must leave alone, and the checksums behind it."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from agentic_base.redaction.patterns import (
    CREDENTIAL,
    PatternDetector,
    bsn_is_valid,
    iban_is_valid,
    is_a_reference,
    looks_generated,
    luhn_is_valid,
)
from agentic_base.redaction.redact import replace_spans


def _redact(text: str) -> str:
    return replace_spans(text, PatternDetector().detect(text)).text


def _credentials(text: str) -> str:
    """What the `credentials` setting of the call log writes: keys and tokens only."""
    found = [s for s in PatternDetector().detect(text) if s.entity == CREDENTIAL]
    return replace_spans(text, found).text


# Credentials are assembled at run time so no literal in this file has a real token's shape.
_GITHUB = "gh" + "p_" + "a1B2" * 9
_GITLAB = "glp" + "at-" + "x" * 20
_HF = "h" + "f_" + "Q" * 34
_GATEWAY_KEY = "aaaa0000bbbb" + "-0123abcd-0aec-4df0-93f0-" + "0123456789ab"
_HEX_40 = "3f8a9c0d1e2f" + "3a4b5c6d7e8f" + "9a0b1c2d3e4f" + "5a6b"

_SRC = Path(__file__).resolve().parents[2] / "src"
_DETECT_STDIN = (
    "import sys; from agentic_base.redaction.patterns import PatternDetector; "
    "PatternDetector().detect(sys.stdin.read())"
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Mail maria.jansen@example.org now.", "Mail <EMAIL_ADDRESS> now."),
        (
            "Call +31 6 1234 5678, 020-7654321 or 06 12345678.",
            "Call <PHONE_NUMBER>, <PHONE_NUMBER> or <PHONE_NUMBER>.",
        ),
        (
            "IBAN NL91ABNA0417164300 or NL91 ABNA 0417 1643 00.",
            "IBAN <IBAN_CODE> or <IBAN_CODE>.",
        ),
        ("Card 4111 1111 1111 1111.", "Card <CREDIT_CARD>."),
        ("BSN 123456782 and 1234.56.782.", "BSN <NL_BSN> and <NL_BSN>."),
        ("Hosts 192.0.2.10 and 2001:db8::1.", "Hosts <IP_ADDRESS> and <IP_ADDRESS>."),
        (f"export GITHUB_TOKEN={_GITHUB}", "export GITHUB_TOKEN=<CREDENTIAL>"),
        (
            f"git clone https://oauth2:{_GITLAB}@host/repo",
            "git clone https://oauth2:<CREDENTIAL>@host/repo",
        ),
        (
            f"HF_TOKEN {_HF} and key {_GATEWAY_KEY}",
            "HF_TOKEN <CREDENTIAL> and key <CREDENTIAL>",
        ),
        ("Authorization: Bearer " + "t" * 32, "Authorization: Bearer <CREDENTIAL>"),
        ('password = "hunter22secret"', 'password = "<CREDENTIAL>"'),
        ("password=hunter22secret", "password=<CREDENTIAL>"),
        ("password: hunter22secret", "password: <CREDENTIAL>"),
        ("PGPASSWORD=hunter22secret psql", "PGPASSWORD=<CREDENTIAL> psql"),
        ("export OPENAI_API_KEY=k3y" + "x" * 20, "export OPENAI_API_KEY=<CREDENTIAL>"),
        (
            "aws_secret_access_key = " + "wJalr/K7" * 5,
            "aws_secret_access_key = <CREDENTIAL>",
        ),
        ("GET /feed?token=a1b2c3d4e5&page=2", "GET /feed?token=<CREDENTIAL>&page=2"),
        (
            'password = "correct horse battery staple"',
            'password = "<CREDENTIAL>"',
        ),
        (f"secret_key_base: {_HEX_40}", "secret_key_base: <CREDENTIAL>"),
        (f'"secret_key_base": "{_HEX_40}"', '"secret_key_base": "<CREDENTIAL>"'),
        (f"export SECRET_KEY_BASE={_HEX_40}", "export SECRET_KEY_BASE=<CREDENTIAL>"),
        (
            "url = redis://:made-up-pass-9@cache:6379/0",
            "url = redis://:<CREDENTIAL>@cache:6379/0",
        ),
    ],
)
def test_each_identifier_is_replaced_by_its_type(text, expected) -> None:
    assert _redact(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "DATABASE_URL=postgres://app:not-a-real-secret-4711@example.org:5432/app",
            "DATABASE_URL=postgres://app:<CREDENTIAL>@example.org:5432/app",
        ),
        (
            "git push https://deploy:made-up-token-77@example.org/group/repo.git",
            "git push https://deploy:<CREDENTIAL>@example.org/group/repo.git",
        ),
        (
            "mysql://app:p@ss-made-up-1@example.org/app",
            "mysql://app:<CREDENTIAL>@example.org/app",
        ),
    ],
)
def test_a_password_in_a_url_is_masked_and_the_user_and_host_are_kept(
    text, expected
) -> None:
    """Found where a scan copied lines of an exposed `.env` file into its report."""
    assert _credentials(text) == expected


def test_with_every_shape_on_a_url_password_takes_the_host_with_it() -> None:
    """`PASSWORD@example.org` is an email address too, and a partial overlap removes both."""
    text = "postgres://app:not-a-real-secret-4711@example.org:5432/app"

    assert _redact(text) == "postgres://app:<CREDENTIAL>:5432/app"


@pytest.mark.parametrize(
    "text",
    [
        "postgres://app:${DB_PASSWORD}@example.org/app",
        "postgres://app:<password>@example.org/app",
        "ssh://git@example.org:22/group/repo.git",
        "https://git.example.org:8443/group/repo?next=/login@home",
        "see https://www.example.org:443 and mail bob@example.org",
    ],
)
def test_a_url_without_a_password_in_it_keeps_every_credential_free_part(text) -> None:
    assert _credentials(text) == text


def test_a_private_key_block_is_removed_whole() -> None:
    header, footer = (
        "-----BEGIN OPENSSH PRIVATE" + " KEY-----",
        "-----END OPENSSH PRIVATE" + " KEY-----",
    )
    text = f"cat id_ed25519\n{header}\nb3BlbnNzaC1rZXk\nAAAAB3NzaC1\n{footer}\ndone"

    assert _redact(text) == "cat id_ed25519\n<CREDENTIAL>\ndone"


@pytest.mark.parametrize(
    "text",
    [
        "The job 12345678 failed after 7200 seconds on partition gpu_h100.",
        "max_model_len 262144, epoch 1777386525123, Python 3.10.12, version 1.2.3",
        "commit 1fcf13e85f4eef5394e1fcd406cf2ca9ea82351d at 12:30:45",
        "token = self.token and the session_id is 42",
        "Client(token=self.token, password=password)",
        'password = os.environ["DB_PASSWORD"]',
        "export TOKEN=${GITLAB_TOKEN}",
        "max_tokens: 4096000000, prompt_tokens=1234",
        "token_type: bearer, secret_key_name: x, password_min_length: 12",
        "token_expires_at: 1777386525123 and token_expiry: 2026-11-30T12:00:00Z",
        'password_prompt: "Enter the password for the account"',
    ],
)
def test_numbers_hashes_and_versions_in_an_agent_transcript_are_left_alone(
    text,
) -> None:
    assert _redact(text) == text


@pytest.mark.parametrize(
    "text",
    [
        'keep = { token = "json:token" }',
        "token=header:X-Auth-Token and session_token=cookie:sessionid",
        'password = "${DB_PASSWORD}"',
        'api_key = "{env:API_KEY}"',
        'password = "<CREDENTIAL>"',
    ],
)
def test_a_value_that_says_where_the_secret_is_is_not_taken_for_it(text) -> None:
    """A scanner's rule files read a token out of a reply with `token = "json:token"`."""
    assert _redact(text) == text


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("json:token", True),
        ("header:X-Auth-Token", True),
        ("env:DB_PASSWORD", True),
        ("{env:DB_PASSWORD}", True),
        ("${DB_PASSWORD}", True),
        ("$DB_PASSWORD", True),
        ("<password>", True),
        ("<API_KEY>", True),
        ("jsonx:token", False),
        ("json:two words", False),
        ("hunter22secret", False),
        ("$3cr3t-Pa55word", False),
        ("$ecretPass9", False),
        ("{k7Qm2pXz9LwR4tYb}", False),
        ("<k7Qm2pXz9LwR4tYb>", False),
    ],
)
def test_a_reference_is_a_known_prefix_or_a_placeholder(value, expected) -> None:
    assert is_a_reference(value) is expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('password = "$3cr3t-Pa55word"', 'password = "<CREDENTIAL>"'),
        ('password = "$Up3r$ecret!"', 'password = "<CREDENTIAL>"'),
        ('api_key: "<k7Qm2pXz9LwR4tYb>"', 'api_key: "<CREDENTIAL>"'),
        (
            "postgres://app:$ecretPass9@example.org/app",
            "postgres://app:<CREDENTIAL>@example.org/app",
        ),
        (
            "postgres://app:$DB_PASSWORD@example.org/app",
            "postgres://app:$DB_PASSWORD@example.org/app",
        ),
    ],
)
def test_a_secret_that_starts_like_a_reference_is_still_masked(text, expected) -> None:
    """A secret that starts like a reference, such as `$3cr3t-Pa55word`, is masked, because
    keeping it would leak it."""
    assert _credentials(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "password-" * 3000,
        "secret_key-" * 3000,
        "token-" * 5000 + "x",
        "a." * 10000 + "://x:" + "y" * 10000,
        "Aa0-_" * 6000,
    ],
)
def test_a_long_run_of_name_characters_is_scanned_in_linear_time(text) -> None:
    """The layer reads text a caller controls, so a slow rule is a regular-expression denial of
    service. Before 0.11.4, 4,500 characters of `password-password-…` took a minute.

    The scan runs in a fresh interpreter with a time limit, so that a slow rule fails this test
    instead of holding the runner until the job's own limit stops it.
    """
    subprocess.run(
        [sys.executable, "-c", _DETECT_STDIN],
        input=text,
        text=True,
        capture_output=True,
        check=True,
        env={"PATH": "/usr/bin:/bin", "PYTHONPATH": str(_SRC), "HOME": "/tmp"},
        timeout=10,
    )


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (_HEX_40, True),
        ("wJalr/K7" * 3, True),
        ("1777386525123456", False),
        ("2026-11-30T12:00:00Z", False),
        ("abcdefghijklmnopqrst", False),
        ("a1b2c3d4e5", False),
    ],
)
def test_a_generated_key_is_long_with_letters_and_digits_from_one_alphabet(
    value, expected
) -> None:
    assert looks_generated(value) is expected


def test_the_gateway_key_shape_has_six_groups() -> None:
    """A scanner with one UUID group too few matched no real key."""
    five_groups = "aaaa0000bbbb-0123abcd-0aec-4df0-0123456789ab"

    assert _redact(f"key {_GATEWAY_KEY}") == "key <CREDENTIAL>"
    assert _redact(f"key {five_groups}") == f"key {five_groups}"


def test_an_overlap_is_named_by_the_more_specific_shape() -> None:
    """The digit groups inside an IBAN also look like a phone number."""
    found = PatternDetector().detect("NL91 ABNA 0417 1643 00")

    assert replace_spans("NL91 ABNA 0417 1643 00", found).found == {"IBAN_CODE": 1}


@pytest.mark.parametrize(
    ("check", "valid", "invalid"),
    [
        (iban_is_valid, "NL91ABNA0417164300", "NL91ABNA0417164301"),
        (luhn_is_valid, "4111111111111111", "4111111111111112"),
        (bsn_is_valid, "123456782", "123456783"),
    ],
)
def test_a_checksum_decides(check, valid, invalid) -> None:
    assert check(valid) is True
    assert check(invalid) is False


def test_a_card_number_must_start_like_a_card() -> None:
    """A millisecond timestamp is thirteen digits and passes Luhn one time in ten."""
    assert luhn_is_valid("1777386525123") is False
