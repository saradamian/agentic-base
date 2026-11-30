"""Identifiers found by their shape, with the checksum where one exists. Standard library only.

This is the layer that always runs, before any model and whether or not a model is reachable,
and its findings are masked before text is sent to one: a credential or a bank number in a
transcript never leaves the service for detection.

Checksums carry the precision. An IBAN must pass mod 97, a card number the Luhn check and a
known leading digit, a citizen service number the eleven test, an IP address the standard
library's parser. Phone numbers are matched in international form, or in Dutch national form
with ten digits, because a looser rule redacts job ids and timestamps.

Credentials merge what agentic-env's two corpus scanners each had and the other lacked. A
credential is redacted whatever surrounds it: a token pasted into a shell transcript carries no
label.
"""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Callable
from dataclasses import dataclass

from agentic_base.redaction.redact import Span

EMAIL = "EMAIL_ADDRESS"
PHONE = "PHONE_NUMBER"
IBAN = "IBAN_CODE"
CARD = "CREDIT_CARD"
IP = "IP_ADDRESS"
BSN = "NL_BSN"
CREDENTIAL = "CREDENTIAL"

PATTERN_ENTITIES: tuple[str, ...] = (CREDENTIAL, EMAIL, PHONE, IBAN, CARD, IP, BSN)


def iban_is_valid(candidate: str) -> bool:
    compact = candidate.replace(" ", "").upper()
    if (
        not 15 <= len(compact) <= 34
        or not compact[:2].isalpha()
        or not compact[2:4].isdigit()
    ):
        return False
    rearranged = compact[4:] + compact[:4]
    digits = "".join(str(int(c, 36)) for c in rearranged)
    return int(digits) % 97 == 1


def luhn_is_valid(candidate: str) -> bool:
    digits = [int(c) for c in candidate if c.isdigit()]
    if (
        not 13 <= len(digits) <= 19
        or digits[0] not in (3, 4, 5, 6)
        or len(set(digits)) == 1
    ):
        return False
    total = 0
    for i, d in enumerate(reversed(digits)):
        if i % 2:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


def bsn_is_valid(candidate: str) -> bool:
    digits = [int(c) for c in candidate if c.isdigit()]
    if len(digits) != 9 or sum(digits) == 0:
        return False
    weighted = sum(d * w for d, w in zip(digits[:8], range(9, 1, -1), strict=True))
    return (weighted - digits[8]) % 11 == 0


def phone_is_plausible(candidate: str) -> bool:
    digits = sum(c.isdigit() for c in candidate)
    if candidate.startswith("+"):
        return 8 <= digits <= 15
    return digits == 10 and candidate.lstrip("(").startswith("0")


def ip_is_valid(candidate: str) -> bool:
    try:
        ipaddress.ip_address(candidate)
    except ValueError:
        return False
    return True


def could_not_be_code(value: str) -> bool:
    """Whether a bare value after a secret's name can be taken for the secret.

    An agent reads source, and `token = self.token` or `password=password` is code, not a leak.
    A value counts when it has no brackets, does not start with `$`, is not a reference such as
    `json:token`, and has a digit or a character no identifier has. A bare secret that is one
    lowercase word is missed; quoted, it is not.
    """
    if (
        value.startswith("$")
        or any(c in value for c in "()[]{}")
        or is_a_reference(value)
    ):
        return False
    return any(c.isdigit() or not (c.isalnum() or c in "._-") for c in value)


#: Prefixes that say where a value is read from: `json:token` is the field to take a token from,
#: `env:DB_PASSWORD` the variable that holds it.
_REFERENCE_PREFIXES = ("env", "file", "json", "header", "cookie")


def is_a_reference(value: str) -> bool:
    """Whether *value* names the place where a secret is kept, and is not the secret itself.

    `${DB_PASSWORD}`, `$DB_PASSWORD` and `{env:DB_PASSWORD}` are expanded later, `json:token`
    names a field, and `<password>` or `<CREDENTIAL>` is a placeholder or a value already
    redacted. The shapes are narrow because the two mistakes cost different things: a reference
    taken for a secret is masked and loses nothing, but a secret taken for a reference is kept.
    That is why `$3cr3t-Pa55word` and `<k7Qm2pXz9LwR4tYb>` are not references.
    """
    if value.startswith("${") and value.endswith("}"):
        return True
    if value.startswith("$"):
        name = value[1:]
        return name.isascii() and name.isidentifier() and name == name.upper()
    if value.startswith("{") and value.endswith("}"):
        return _has_a_reference_prefix(value[1:-1])
    if value.startswith("<") and value.endswith(">"):
        inner = value[1:-1]
        return bool(inner) and all(
            c.isascii() and (c.isalpha() or c in "_- ") for c in inner
        )
    return _has_a_reference_prefix(value)


def _has_a_reference_prefix(value: str) -> bool:
    prefix, colon, rest = value.partition(":")
    return (
        bool(colon)
        and prefix.lower() in _REFERENCE_PREFIXES
        and bool(rest)
        and all(c.isalnum() or c in "._-/[]" for c in rest)
    )


def looks_generated(value: str) -> bool:
    """Whether *value* has the shape of a generated key: long, one alphabet, letters and digits.

    Applied where the name alone is weak evidence: a name where the secret word is not last.
    `secret_key_base` is such a name and holds a secret, but so are `token_type: bearer` and
    `password_min_length: 12`, which do not. Sixteen characters or more from the alphabets of
    hex, base64 and base64url, with at least one letter and one digit, keeps the first and
    leaves the others, and leaves a timestamp, which has no letter or has a colon.
    """
    return (
        len(value) >= 16
        and all(c.isascii() and (c.isalnum() or c in "+/=_.-") for c in value)
        and any(c.isalpha() for c in value)
        and any(c.isdigit() for c in value)
    )


def _not_a_reference(value: str) -> bool:
    return not is_a_reference(value)


@dataclass(frozen=True)
class _Rule:
    entity: str
    pattern: re.Pattern[str]
    valid: Callable[[str], bool] | None = None
    group: int = 0


_CREDENTIAL_PATTERNS = (
    r"\bsk-(?:proj-)?[A-Za-z0-9_-]{20,}",
    r"\bglpat-[A-Za-z0-9_-]{20,}",
    r"\bgh[pousr]_[A-Za-z0-9]{36,}",
    r"\bgithub_pat_[A-Za-z0-9_]{50,}",
    r"\bhf_[A-Za-z0-9]{34,}",
    r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b",
    r"\bxox[abprs]-[A-Za-z0-9-]{10,}",
    r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}",
    r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP |ENCRYPTED )?PRIVATE KEY-----"
    r"(?:[\s\S]*?-----END (?:RSA |EC |DSA |OPENSSH |PGP |ENCRYPTED )?PRIVATE KEY-----|[^\n]*)",
    # An API key in the shape a model-serving gateway issues: twelve hex, then a full UUID.
    r"\b[0-9a-f]{12}-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b",
)

_SECRET_WORD = (
    r"(?:password|passwd|pwd|secret|secret[_-]?key|api[_-]?key|access[_-]?key"
    r"|auth[_-]?token|token)"
)

# These rules must run in linear time, because they read text a caller controls. A name may start
# only where no name character precedes it (a negative lookbehind), so each run of name characters
# is tried once. The scans that run to the end of a name are possessive or atomic (`*+` and
# `(?>…)`, both new in Python 3.11), so they never give back what they matched. Before 0.11.4 a
# name could start after every `-`. The rules were then quadratic on a long dashed run, and cubic
# where a rule had two lazy scans: 4,500 characters of `password-password-…` took a minute.

#: The name of a secret and its separator: `password=`, `PGPASSWORD=`, `"api_key": `,
#: `aws_secret_access_key = `. The name may carry a prefix; it must end in one of these words.
#: The lookahead checks first that a separator follows the name at all.
_SECRET_NAME = (
    r"(?i)(?<![\w-])(?=[\w-]*+[\"']?\s*[:=])[\w-]*?"
    + _SECRET_WORD
    + r"[\"']?\s*[:=]\s*"
)

#: The same words where the secret word is not last: `secret_key_base: `, `TOKEN_VALUE=`. The
#: rest of the name starts with `_` or `-`, so `max_tokens: ` is not one.
_SECRET_NAME_THEN_MORE = (
    r"(?i)(?<![\w-])(?>[\w-]*?" + _SECRET_WORD + r"[_-][\w-]*+)[\"']?\s*[:=]\s*"
)

#: The password in a URL's userinfo, `postgres://app:PASSWORD@db:5432/app`, without the user
#: and the host. With every shape on, a password followed by `@` and a dotted host also has an
#: email address's shape, and the merged span takes the host too. The password runs to the last
#: `@` before the path, because a password written with an unescaped `@` must not leave its tail
#: behind.
_URL_PASSWORD = r"(?<![A-Za-z0-9+.-])[A-Za-z][A-Za-z0-9+.-]*+://[^\s:/?#@]*:([^\s/?#]+)@(?=[^\s/?#@])"

_RULES: tuple[_Rule, ...] = (
    *(_Rule(CREDENTIAL, re.compile(p)) for p in _CREDENTIAL_PATTERNS),
    _Rule(CREDENTIAL, re.compile(r"(?i)\bbearer\s+([A-Za-z0-9._~+/=-]{20,})"), group=1),
    _Rule(CREDENTIAL, re.compile(_URL_PASSWORD), _not_a_reference, group=1),
    # A quoted value runs to its closing quote, spaces included: a passphrase has them.
    _Rule(
        CREDENTIAL,
        re.compile(_SECRET_NAME + r'"([^"\n]{8,})"'),
        _not_a_reference,
        group=1,
    ),
    _Rule(
        CREDENTIAL,
        re.compile(_SECRET_NAME + r"'([^'\n]{8,})'"),
        _not_a_reference,
        group=1,
    ),
    _Rule(
        CREDENTIAL,
        re.compile(_SECRET_NAME + r"([^\s\"'`,;&]{8,})"),
        could_not_be_code,
        group=1,
    ),
    # Where the secret word is not last in the name, the value must look generated as well: the
    # same names cover `token_type: bearer` and `password_min_length: 12`.
    *(
        _Rule(
            CREDENTIAL,
            re.compile(_SECRET_NAME_THEN_MORE + value),
            looks_generated,
            group=1,
        )
        for value in (r'"([^"\n]{16,})"', r"'([^'\n]{16,})'", r"([^\s\"'`,;&]{16,})")
    ),
    _Rule(
        EMAIL,
        re.compile(
            r"(?<![\w.%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}(?![\w-])"
        ),
    ),
    _Rule(
        IBAN,
        re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,4})?\b"),
        iban_is_valid,
    ),
    _Rule(
        CARD, re.compile(r"(?<![\d.])(?:\d[ -]?){12,18}\d(?!\d|\.\d)"), luhn_is_valid
    ),
    _Rule(
        BSN, re.compile(r"(?<![\d.])\d{4}[ .]?\d{2}[ .]?\d{3}(?!\d|\.\d)"), bsn_is_valid
    ),
    _Rule(
        PHONE,
        re.compile(
            r"(?<![\w+-])(?:\+\d{1,3}(?:[ .-]?\(?\d{1,4}\)?){2,5}"
            r"|\(?0\d{1,3}\)?[ -]?\d{2,4}(?:[ -]?\d{2,4}){1,2})(?![\w-])"
        ),
        phone_is_plausible,
    ),
    _Rule(
        IP, re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w]|\.\d)"), ip_is_valid
    ),
    _Rule(
        IP,
        re.compile(r"(?<![\w:])(?:[0-9A-Fa-f]{0,4}:){2,7}[0-9A-Fa-f]{0,4}(?![\w:])"),
        ip_is_valid,
    ),
)


#: When shapes overlap, the more specific one names the merged span: an IBAN's digit groups also
#: look like a phone number.
_PRECEDENCE = {
    CREDENTIAL: 1.0,
    IBAN: 0.95,
    CARD: 0.9,
    BSN: 0.85,
    EMAIL: 0.8,
    IP: 0.7,
    PHONE: 0.6,
}


class PatternDetector:
    """Find identifiers by shape and checksum."""

    name = "patterns"

    def detect(self, text: str) -> list[Span]:
        spans: list[Span] = []
        for rule in _RULES:
            for match in rule.pattern.finditer(text):
                value = match.group(rule.group)
                if not value or (rule.valid and not rule.valid(value.strip())):
                    continue
                start, end = match.span(rule.group)
                spans.append(Span(start, end, rule.entity, _PRECEDENCE[rule.entity]))
        return spans
