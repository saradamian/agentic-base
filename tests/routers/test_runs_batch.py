"""The batch write: one hold on the tenant's chain, an answer for each record, a writer's key honoured."""

import hashlib
import hmac
import json
from datetime import UTC, datetime
from itertools import count

import pytest
from sqlmodel import Session, col, select

from agentic_base.config import get_settings
from agentic_base.domain import audit
from agentic_base.domain.run_record import DigestKeys, RunRecord, RunRecordCreate
from agentic_base.limits import get_limits
from agentic_base.retention_sweep import erase_run
from agentic_base.routers.runs import get_digest_keys

# Test keys, not secrets: long enough for the keyring's rule and nothing else.
KEY_1 = "k1:" + "1" * 32
KEY_2 = "k2:" + "2" * 32


def _record(**kwargs) -> dict:
    body = {
        "tenant": "tenant-a",
        "code_revision": "abc1234",
        "model": "some-model",
        "precision": "bf16",
        "prompt_tokens": 120,
        "completion_tokens": 40,
    }
    body.update(kwargs)
    return body


def _batch(test_client, records):
    return test_client.post("/runs/batch", json={"records": records})


def _rows_with_key(engine, key: str) -> list[RunRecord]:
    with Session(engine) as session:
        return list(
            session.exec(select(RunRecord).where(col(RunRecord.source_key) == key))
        )


@pytest.fixture(autouse=True)
def digest_keys(monkeypatch):
    """The service's SOURCE_DIGEST_KEYS, KEY_1 unless a test sets others."""

    def use(value: str) -> None:
        monkeypatch.setenv("SOURCE_DIGEST_KEYS", value)
        get_settings.cache_clear()
        get_digest_keys.cache_clear()

    use(KEY_1)
    yield use
    monkeypatch.delenv("SOURCE_DIGEST_KEYS", raising=False)
    get_settings.cache_clear()
    get_digest_keys.cache_clear()


@pytest.fixture
def batch_limit(monkeypatch):
    def set_limit(most: int) -> None:
        monkeypatch.setenv("AP_BATCH_MAX_RECORDS", str(most))
        get_limits.cache_clear()

    yield set_limit
    monkeypatch.delenv("AP_BATCH_MAX_RECORDS", raising=False)
    get_limits.cache_clear()


def test_each_record_of_a_batch_is_written_with_its_own_entry_and_the_chain_verifies(
    test_client,
) -> None:
    response = _batch(test_client, [_record(source_key=f"req-{i}") for i in range(3)])

    assert response.status_code == 200
    body = response.json()
    assert (body["tenant"], body["created"], body["recorded"], body["refused"]) == (
        "tenant-a",
        3,
        0,
        0,
    )
    assert [answer["index"] for answer in body["answers"]] == [0, 1, 2]
    run_ids = [answer["run_id"] for answer in body["answers"]]
    assert len(set(run_ids)) == 3
    for run_id in run_ids:
        assert [
            entry["event"]
            for entry in test_client.get(f"/runs/{run_id}/history").json()
        ] == ["created"]
    integrity = test_client.get("/runs/integrity", params={"tenant": "tenant-a"}).json()
    assert integrity["intact"] and integrity["entries_checked"] == 3


def test_a_batch_holds_the_tenants_chain_once_whatever_its_size(
    test_client, monkeypatch
) -> None:
    held = []
    lock = audit.lock

    def counting_lock(session, tenant):
        held.append(tenant)
        lock(session, tenant)

    monkeypatch.setattr(audit, "lock", counting_lock)

    _batch(test_client, [_record(item=f"request-{i}") for i in range(5)])

    assert held == ["tenant-a"]


def test_a_refused_record_does_not_stop_the_others_and_says_why(test_client) -> None:
    records = [
        _record(item="ok-1"),
        _record(item="unscored", resolved=True),
        _record(item="sensitive", classification="health", isolation_tier="community"),
        _record(item="ok-2"),
    ]

    body = _batch(test_client, records).json()

    assert [answer["outcome"] for answer in body["answers"]] == [
        "created",
        "refused",
        "refused",
        "created",
    ]
    assert "label_source" in body["answers"][1]["reason"]
    assert "community" in body["answers"][2]["reason"]
    assert body["answers"][1]["run_id"] == body["answers"][2]["run_id"] == ""
    assert (body["created"], body["refused"]) == (2, 2)
    assert (
        test_client.get("/runs/integrity", params={"tenant": "tenant-a"}).json()[
            "entries_checked"
        ]
        == 2
    )


def test_a_record_sent_again_under_its_key_is_answered_as_recorded_and_written_once(
    test_client, engine
) -> None:
    first = _batch(test_client, [_record(source_key="req-7")]).json()["answers"][0]

    again = _batch(test_client, [_record(source_key="req-7")]).json()

    assert again["answers"][0] == {
        "index": 0,
        "outcome": "recorded",
        "run_id": first["run_id"],
        "reason": "",
    }
    assert (again["created"], again["recorded"]) == (0, 1)
    assert len(_rows_with_key(engine, "req-7")) == 1


def test_a_key_that_comes_twice_in_one_batch_is_written_once(
    test_client, engine
) -> None:
    answers = _batch(
        test_client, [_record(source_key="req-8"), _record(source_key="req-8")]
    ).json()["answers"]

    assert [answer["outcome"] for answer in answers] == ["created", "recorded"]
    assert answers[0]["run_id"] == answers[1]["run_id"]
    assert len(_rows_with_key(engine, "req-8")) == 1


def test_the_same_key_with_different_content_is_refused_and_nothing_is_overwritten(
    test_client, engine
) -> None:
    _batch(test_client, [_record(source_key="req-9", prompt_tokens=120)])

    answer = _batch(
        test_client, [_record(source_key="req-9", prompt_tokens=121)]
    ).json()["answers"][0]

    assert answer["outcome"] == "refused" and "different content" in answer["reason"]
    assert [row.prompt_tokens for row in _rows_with_key(engine, "req-9")] == [120]


def test_records_without_a_key_are_never_compared(test_client) -> None:
    answers = _batch(test_client, [_record(), _record()]).json()["answers"]

    assert [answer["outcome"] for answer in answers] == ["created", "created"]
    assert answers[0]["run_id"] != answers[1]["run_id"]


def test_the_same_key_in_another_tenant_names_another_record(test_client) -> None:
    first = _batch(test_client, [_record(source_key="req-10")]).json()["answers"][0]

    other = _batch(
        test_client, [_record(tenant="tenant-b", source_key="req-10")]
    ).json()["answers"][0]

    assert other["outcome"] == "created" and other["run_id"] != first["run_id"]


def test_a_single_write_honours_the_key(test_client) -> None:
    created = test_client.post("/runs", json=_record(source_key="req-11"))
    again = test_client.post("/runs", json=_record(source_key="req-11"))
    different = test_client.post(
        "/runs", json=_record(source_key="req-11", completion_tokens=41)
    )

    assert created.status_code == 201
    assert (
        again.status_code == 200 and again.json()["run_id"] == created.json()["run_id"]
    )
    assert (
        different.status_code == 422
        and "different content" in different.json()["detail"]
    )


def test_a_label_added_later_does_not_make_a_resent_record_look_different(
    test_client,
) -> None:
    run_id = test_client.post("/runs", json=_record(source_key="req-12")).json()[
        "run_id"
    ]
    labelled = test_client.post(
        f"/runs/{run_id}/label",
        json={
            "resolved": True,
            "label_source": "official_harness",
            "instrument": "harness 1.0",
        },
    )
    assert labelled.status_code == 200

    again = test_client.post("/runs", json=_record(source_key="req-12"))

    assert again.status_code == 200 and again.json()["run_id"] == run_id


class _NumberingRedactor:
    """Replaces a name with a new number each time, as a detector built on a model may differ run to run."""

    instrument = "numbering 1.0"

    def __init__(self) -> None:
        self._next = count(1)

    def redact(self, text):
        from agentic_base.redaction import Redacted

        found = text.count("Maria")
        for _ in range(found):
            text = text.replace("Maria", f"<PERSON-{next(self._next)}>", 1)
        return Redacted(text=text, found={"PERSON": found})


def test_a_resent_record_is_compared_as_the_writer_sent_it_not_as_it_was_redacted(
    app, test_client
) -> None:
    from agentic_base.redaction.configured import get_redactor

    redactor = _NumberingRedactor()
    app.dependency_overrides[get_redactor] = lambda: redactor
    record = _record(
        source_key="req-13", messages=[{"role": "user", "content": "hi Maria"}]
    )
    try:
        first = _batch(test_client, [record]).json()["answers"][0]
        again = _batch(test_client, [record]).json()["answers"][0]
    finally:
        app.dependency_overrides.pop(get_redactor)

    assert first["outcome"] == "created"
    assert again == {
        "index": 0,
        "outcome": "recorded",
        "run_id": first["run_id"],
        "reason": "",
    }
    stored = test_client.get(f"/runs/{first['run_id']}").json()
    assert stored["messages"] == [{"role": "user", "content": "hi <PERSON-1>"}]


def test_an_erased_record_sent_again_is_not_written_again(test_client, engine) -> None:
    record = _record(
        source_key="req-14",
        messages=[{"role": "user", "content": "my address is here"}],
    )
    run_id = test_client.post("/runs", json=record).json()["run_id"]
    with Session(engine) as session:
        assert erase_run(session, run_id, "the person asked", datetime.now(UTC))

    again = test_client.post("/runs", json=record)

    assert again.status_code == 200 and again.json()["run_id"] == run_id
    (row,) = _rows_with_key(engine, "req-14")
    assert row.messages == [] and row.source_digest == ""


def test_a_batch_of_two_tenants_is_refused_whole(test_client, engine) -> None:
    response = _batch(
        test_client,
        [_record(source_key="a-1"), _record(tenant="tenant-b", source_key="b-1")],
    )

    assert response.status_code == 422 and "one tenant" in response.json()["detail"]
    assert _rows_with_key(engine, "a-1") == [] and _rows_with_key(engine, "b-1") == []


def test_a_batch_with_no_records_or_too_many_is_refused_whole(
    test_client, engine, batch_limit
) -> None:
    batch_limit(2)

    empty = _batch(test_client, [])
    too_many = _batch(test_client, [_record(source_key=f"over-{i}") for i in range(3)])

    assert empty.status_code == too_many.status_code == 422
    assert "from 1 to 2 records" in too_many.json()["detail"]
    assert _rows_with_key(engine, "over-0") == []


def test_a_batch_for_a_tenant_the_token_may_not_write_is_refused_whole(
    app, test_client, engine
) -> None:
    from agentic_base.auth import Access, caller_access

    app.dependency_overrides[caller_access] = lambda: Access(
        tenants=frozenset({"tenant-b"}), actor="token:b"
    )
    try:
        response = _batch(test_client, [_record(source_key="denied-1")])
    finally:
        app.dependency_overrides.pop(caller_access)

    assert response.status_code == 403
    assert _rows_with_key(engine, "denied-1") == []


def test_no_response_carries_the_digest_of_what_redaction_removed(test_client) -> None:
    created = test_client.post(
        "/runs",
        json=_record(source_key="req-15", messages=[{"role": "user", "content": "hi"}]),
    )
    again = test_client.post(
        "/runs",
        json=_record(source_key="req-15", messages=[{"role": "user", "content": "hi"}]),
    )
    fetched = test_client.get(f"/runs/{created.json()['run_id']}")
    exported = test_client.get("/runs/export", params={"tenant": "tenant-a"})

    for body in (created.text, again.text, fetched.text, exported.text):
        assert "source_digest" not in body


def test_the_digest_is_keyed_so_a_reader_of_the_row_cannot_test_guesses_against_it(
    test_client, engine
) -> None:
    record = _record(
        source_key="req-16",
        messages=[{"role": "user", "content": "write to someone@example.org"}],
    )
    test_client.post("/runs", json=record)

    (row,) = _rows_with_key(engine, "req-16")
    # The canonical form is in the public source, so a reader can rebuild it with any guess.
    sent = RunRecordCreate.model_validate(record).model_dump(mode="json")
    content = json.dumps(
        sent, sort_keys=True, separators=(",", ":"), default=str
    ).encode()
    secret = KEY_1.partition(":")[2].encode()
    key_id, check, mac = row.source_digest.split(":")
    assert key_id == "k1"
    assert check == hmac.new(secret, b"key check", hashlib.sha256).hexdigest()[:8]
    assert mac != hashlib.sha256(content).hexdigest()
    assert mac == hmac.new(secret, content, hashlib.sha256).hexdigest()


def test_a_secret_changed_under_the_same_id_is_refused_as_a_changed_key_not_as_different_content(
    test_client, engine, digest_keys
) -> None:
    test_client.post("/runs", json=_record(source_key="req-22"))

    digest_keys("k1:" + "3" * 32)  # the same id, a new secret
    single = test_client.post("/runs", json=_record(source_key="req-22"))
    batch = test_client.post(
        "/runs/batch", json={"records": [_record(source_key="req-22")]}
    ).json()

    assert single.status_code == 422
    assert "'k1', whose secret has changed" in single.json()["detail"]
    assert "different content" not in single.json()["detail"]
    assert batch["answers"][0]["outcome"] == "refused"
    assert "whose secret has changed" in batch["answers"][0]["reason"]
    assert len(_rows_with_key(engine, "req-22")) == 1


def test_a_rotated_key_still_recognises_a_resend_until_the_old_key_is_dropped(
    test_client, engine, digest_keys
) -> None:
    first = test_client.post("/runs", json=_record(source_key="req-20")).json()[
        "run_id"
    ]

    digest_keys(f"{KEY_2},{KEY_1}")
    again = test_client.post("/runs", json=_record(source_key="req-20"))
    test_client.post("/runs", json=_record(source_key="req-21"))
    digest_keys(KEY_2)
    after_the_drop = test_client.post("/runs", json=_record(source_key="req-20"))

    assert again.status_code == 200 and again.json()["run_id"] == first
    assert _rows_with_key(engine, "req-21")[0].source_digest.startswith("k2:")
    assert (
        after_the_drop.status_code == 422 and "'k1'" in after_the_drop.json()["detail"]
    )
    assert len(_rows_with_key(engine, "req-20")) == 1


def test_without_digest_keys_a_record_with_a_key_is_refused_and_one_without_is_written(
    test_client, digest_keys
) -> None:
    digest_keys("")

    single = test_client.post("/runs", json=_record(source_key="req-30"))
    answers = _batch(test_client, [_record(source_key="req-31"), _record()]).json()[
        "answers"
    ]

    assert single.status_code == 422 and "SOURCE_DIGEST_KEYS" in single.json()["detail"]
    assert [answer["outcome"] for answer in answers] == ["refused", "created"]
    assert "SOURCE_DIGEST_KEYS" in answers[0]["reason"]


@pytest.mark.parametrize(
    "value", ["k1", "k1:short", ":" + "1" * 32, f"{KEY_1},{KEY_1}"]
)
def test_a_malformed_keyring_is_refused_and_fails_the_start(value, digest_keys) -> None:
    with pytest.raises(ValueError):
        DigestKeys.parse(value)
    digest_keys(value)
    with pytest.raises(ValueError):
        get_digest_keys()


def test_a_batch_whose_tenant_is_not_text_is_refused_whole(test_client) -> None:
    for tenant in (["tenant-a"], None, 7):
        response = _batch(test_client, [_record(tenant=tenant)])
        assert response.status_code == 422 and "one tenant" in response.json()["detail"]


@pytest.mark.parametrize(
    "pasted",
    [
        "Zq7Xw2Lr9Tk4Vb8Nc1Hd5Fg3Jm6Pq0Rs8Tu",  # a bare secret, with no id
        "Zq7Xw2Lr9Tk4Vb8Nc1Hd:5Fg3Jm6Pq0Rs8TuVw2Xy4Za6",  # a bare secret that holds a colon
        "Summer2026:Zq7Xw2Lr9Tk4",  # one whose first part has the shape of a short name
    ],
)
def test_a_malformed_keyring_never_quotes_what_could_be_its_secret(pasted) -> None:
    # Made-up values in the shape of a secret: the message goes to the start-up log.
    with pytest.raises(ValueError) as refused:
        DigestKeys.parse(pasted)

    message = str(refused.value)
    assert message.startswith(
        "SOURCE_DIGEST_KEYS has an entry that is not <id>:<secret>"
    )
    assert message.endswith(": entry 1")
    for part in pasted.split(":"):
        assert part[:6] not in message


def test_a_malformed_keyring_names_the_entry_by_its_position() -> None:
    with pytest.raises(ValueError, match=r": entry 2$"):
        DigestKeys.parse(f"{KEY_1},k2:short")


def test_the_refusal_names_the_comma_rule_when_a_comma_splits_a_secret() -> None:
    with pytest.raises(ValueError, match=r"no comma: entry 2$"):
        DigestKeys.parse("k1:" + "1" * 32 + "," + "2" * 32)
