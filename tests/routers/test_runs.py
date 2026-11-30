"""End-to-end tests for the run endpoints."""

import json

from agentic_base.domain.run_record import LabelSource, RunStatus


def _payload(**kwargs) -> dict:
    body = {
        "tenant": "tenant-a",
        "code_revision": "abc1234",
        "item": "task-1",
        "arm": "baseline",
    }
    body.update(kwargs)
    return body


def test_a_recorded_run_can_be_retrieved_by_its_id(test_client) -> None:
    created = test_client.post("/runs", json=_payload()).json()

    fetched = test_client.get(f"/runs/{created['run_id']}")

    assert fetched.status_code == 200
    assert fetched.json()["run_id"] == created["run_id"]


def test_retrieving_an_unknown_run_reports_not_found(test_client) -> None:
    assert test_client.get("/runs/does-not-exist").status_code == 404


def test_labelling_a_run_records_who_decided_and_when(test_client) -> None:
    created = test_client.post("/runs", json=_payload(item="task-2")).json()

    labelled = test_client.post(
        f"/runs/{created['run_id']}/label",
        json={"resolved": True, "label_source": LabelSource.OFFICIAL_HARNESS.value},
    ).json()

    assert labelled["resolved"] is True
    assert labelled["label_source"] == LabelSource.OFFICIAL_HARNESS.value
    assert labelled["labelled_at"] is not None


def test_a_label_without_a_source_is_rejected(test_client) -> None:
    """Provenance is mandatory by construction, not by convention."""
    created = test_client.post("/runs", json=_payload(item="task-3")).json()

    response = test_client.post(
        f"/runs/{created['run_id']}/label", json={"resolved": True}
    )

    assert response.status_code == 422


def test_a_label_whose_source_is_unlabelled_is_rejected_like_a_create(
    test_client,
) -> None:
    """The create route refuses this pair; a label attached later must not slip it past."""
    created = test_client.post("/runs", json=_payload(item="task-3b")).json()

    response = test_client.post(
        f"/runs/{created['run_id']}/label",
        json={"resolved": True, "label_source": "unlabelled"},
    )

    assert response.status_code == 422
    assert "scorer" in response.text


def test_the_validity_report_flags_an_arm_correlated_exclusion(test_client) -> None:
    tenant = "skewed"
    for n in range(20):
        test_client.post(
            "/runs", json=_payload(tenant=tenant, item=f"t{n}", arm="shallow")
        )
    for n in range(20):
        excluded = n < 6
        test_client.post(
            "/runs",
            json=_payload(
                tenant=tenant,
                item=f"t{n}",
                arm="deep",
                status=RunStatus.INFRASTRUCTURE_ERROR.value
                if excluded
                else RunStatus.COMPLETED.value,
                failure_kind="container_removed" if excluded else "",
            ),
        )

    report = test_client.get("/runs/validity/report", params={"tenant": tenant}).json()

    assert report["could_have_flagged"] is True
    assert report["sound"] is False
    assert report["flagged"][0]["channel"] == "container_removed"


def test_recording_a_run_without_a_code_revision_is_refused(test_client) -> None:
    """Placement against a later meaning change cannot be recovered, so it is required now."""
    response = test_client.post("/runs", json={"tenant": "tenant-a", "item": "x"})

    assert response.status_code == 422


def test_an_empty_tenant_or_code_revision_is_refused_not_stored(test_client) -> None:
    """The field is required, but a required string admits "". The recording client refused
    an empty one; a direct HTTP client could write a run with no provenance at all."""
    for field in ("tenant", "code_revision"):
        response = test_client.post("/runs", json={**_payload(item="x"), field: "  "})

        assert response.status_code == 422, field
        assert f"{field} is required" in response.json()["detail"]


def test_recording_an_outcome_without_naming_its_scorer_is_refused(test_client) -> None:
    """A label whose provenance is unknown can be neither cited nor trained on."""
    response = test_client.post("/runs", json=_payload(item="task-9", resolved=True))

    assert response.status_code == 422
    assert "label_source" in response.text


def test_recording_an_outcome_with_its_scorer_is_accepted(test_client) -> None:
    response = test_client.post(
        "/runs",
        json=_payload(
            item="task-10",
            resolved=True,
            label_source=LabelSource.OFFICIAL_HARNESS.value,
        ),
    )

    assert response.status_code == 201


def test_a_run_is_served_as_prov_json_with_its_scorer_attributed(test_client) -> None:
    created = test_client.post("/runs", json=_payload(item="task-prov")).json()
    test_client.post(
        f"/runs/{created['run_id']}/label",
        json={"resolved": True, "label_source": LabelSource.OFFICIAL_HARNESS.value},
    )

    response = test_client.get(
        f"/runs/{created['run_id']}/provenance", params={"format": "prov"}
    )

    assert response.status_code == 200
    doc = response.json()
    (outcome,) = [v for k, v in doc["entity"].items() if k.endswith("/outcome")]
    assert outcome["ab:authority"] == "authoritative"
    assert "wasAttributedTo" in doc


def test_a_run_is_served_as_an_openlineage_event(test_client) -> None:
    created = test_client.post(
        "/runs", json=_payload(item="task-ol", arm="full")
    ).json()

    response = test_client.get(
        f"/runs/{created['run_id']}/provenance", params={"format": "openlineage"}
    )

    assert response.status_code == 200
    event = response.json()
    assert event["job"]["namespace"] == "tenant-a"
    assert event["run"]["facets"]["agenticBaseOutcome"]["authority"] == "none"


def test_a_run_is_served_as_a_process_run_crate(test_client) -> None:
    created = test_client.post("/runs", json=_payload(item="task-crate")).json()

    response = test_client.get(
        f"/runs/{created['run_id']}/provenance", params={"format": "rocrate"}
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/ld+json")
    graph = {e["@id"]: e for e in response.json()["@graph"]}
    assert graph[f"#{created['run_id']}"]["@type"] == "CreateAction"


def test_provenance_of_an_unknown_run_is_not_found(test_client) -> None:
    assert test_client.get("/runs/nope/provenance").status_code == 404


def test_an_unknown_provenance_format_is_refused(test_client) -> None:
    created = test_client.post("/runs", json=_payload(item="task-fmt")).json()

    response = test_client.get(
        f"/runs/{created['run_id']}/provenance", params={"format": "csv"}
    )

    assert response.status_code == 422


def test_an_approval_is_kept_beside_the_run(test_client) -> None:
    created = test_client.post("/runs", json=_payload(item="task-approve")).json()

    response = test_client.post(
        f"/runs/{created['run_id']}/approvals",
        json={
            "action": "git push",
            "decision": "approved",
            "by": "alice@example.org",
            "at": "2026-09-13T10:00:00Z",
        },
    )

    assert response.status_code == 200
    assert response.json()["approvals"][0]["by"] == "alice@example.org"
    fetched = test_client.get(f"/runs/{created['run_id']}").json()
    assert len(fetched["approvals"]) == 1


def test_a_health_run_on_the_community_tier_is_refused_at_the_api(test_client) -> None:
    response = test_client.post(
        "/runs",
        json=_payload(
            item="task-health", classification="health", isolation_tier="community"
        ),
    )

    assert response.status_code == 422


class _Marker:
    instrument = "marker 1.0"

    def redact(self, text):
        from agentic_base.redaction import Redacted

        return Redacted(
            text=text.replace("Maria", "<PERSON>"),
            found={"PERSON": text.count("Maria")},
        )


def test_a_configured_redactor_runs_before_the_transcript_is_written(
    app, test_client
) -> None:
    from agentic_base.redaction.configured import get_redactor

    app.dependency_overrides[get_redactor] = _Marker
    try:
        created = test_client.post(
            "/runs",
            json=_payload(
                item="redact-1", messages=[{"role": "user", "content": "hi Maria"}]
            ),
        ).json()
    finally:
        app.dependency_overrides.pop(get_redactor)

    stored = test_client.get(f"/runs/{created['run_id']}").json()
    assert stored["messages"] == [{"role": "user", "content": "hi <PERSON>"}]
    assert stored["redaction"] == "marker 1.0"


def test_the_writers_redaction_field_does_not_disable_the_servers(
    app, test_client
) -> None:
    """Any writer can set `redaction`; only the server's configuration decides what runs."""
    from agentic_base.redaction.configured import get_redactor

    app.dependency_overrides[get_redactor] = _Marker
    try:
        for claim in ("", "None", "patterns-v1"):
            created = test_client.post(
                "/runs",
                json=_payload(
                    item=f"redact-claim-{claim or 'empty'}",
                    redaction=claim,
                    messages=[{"role": "user", "content": "hi Maria"}],
                ),
            ).json()
            stored = test_client.get(f"/runs/{created['run_id']}").json()
            assert stored["messages"][0]["content"] == "hi <PERSON>", claim
            assert stored["redaction"] == "marker 1.0", claim
            assert stored["extra"]["redaction"]["writer"] == claim
    finally:
        app.dependency_overrides.pop(get_redactor)


def test_without_a_redactor_the_transcript_is_written_as_sent(test_client) -> None:
    created = test_client.post(
        "/runs",
        json=_payload(
            item="redact-2", messages=[{"role": "user", "content": "hi Maria"}]
        ),
    ).json()

    stored = test_client.get(f"/runs/{created['run_id']}").json()
    assert stored["messages"] == [{"role": "user", "content": "hi Maria"}]
    assert stored["redaction"] == "none"


class _Unavailable:
    instrument = "patterns + llm m"

    def redact(self, text):
        from agentic_base.redaction import RedactionUnavailable

        raise RedactionUnavailable("llm: the endpoint answered HTTP 503")

    def patterns_only(self):
        return _Marker()


def _post_with(app, test_client, redactor, **body):
    from agentic_base.redaction.configured import get_redactor

    app.dependency_overrides[get_redactor] = lambda: redactor
    try:
        return test_client.post(
            "/runs",
            json=_payload(messages=[{"role": "user", "content": "hi Maria"}], **body),
        )
    finally:
        app.dependency_overrides.pop(get_redactor)


def test_a_run_is_refused_when_no_name_detector_can_run(app, test_client) -> None:
    response = _post_with(
        app, test_client, _Unavailable(), item="redact-3", classification="internal"
    )

    assert response.status_code == 503
    assert response.headers["retry-after"] == "60"
    assert "not recorded" in response.json()["detail"]


def test_a_public_run_falls_back_to_patterns_and_says_so(app, test_client) -> None:
    response = _post_with(
        app, test_client, _Unavailable(), item="redact-4", classification="public"
    )

    assert response.status_code == 201
    assert response.json()["redaction"] == "marker 1.0"


def test_an_approval_added_later_is_redacted_and_counted_like_the_runs_own(
    app, test_client
) -> None:
    """The endpoint wrote an approval's note as sent, whatever the server's redaction."""
    from agentic_base.redaction.configured import get_redactor

    app.dependency_overrides[get_redactor] = _Marker
    try:
        created = test_client.post(
            "/runs",
            json=_payload(
                item="redact-5", messages=[{"role": "user", "content": "hi Maria"}]
            ),
        ).json()
        response = test_client.post(
            f"/runs/{created['run_id']}/approvals",
            json={
                "action": "send the reply to Maria",
                "decision": "approved",
                "by": "urn:example:bob",
                "at": "2026-10-29",
                "note": "Maria asked twice",
            },
        )
    finally:
        app.dependency_overrides.pop(get_redactor)

    assert response.status_code == 200
    approval = response.json()["approvals"][0]
    assert approval["action"] == "send the reply to <PERSON>"
    assert approval["note"] == "<PERSON> asked twice"
    assert approval["by"] == "urn:example:bob"
    counts = response.json()["extra"]["redaction"]
    assert counts["examined"] == 3
    assert counts["found"] == {"PERSON": 3}
    assert test_client.get("/runs/integrity", params={"tenant": "tenant-a"}).json()[
        "intact"
    ]


def test_an_approval_is_refused_when_no_name_detector_can_run(app, test_client) -> None:
    from agentic_base.redaction.configured import get_redactor

    run_id = test_client.post(
        "/runs", json=_payload(item="redact-6", classification="internal")
    ).json()["run_id"]
    app.dependency_overrides[get_redactor] = _Unavailable
    try:
        response = test_client.post(
            f"/runs/{run_id}/approvals",
            json={"action": "push", "decision": "approved", "by": "b", "at": "now"},
        )
    finally:
        app.dependency_overrides.pop(get_redactor)

    assert response.status_code == 503
    assert "approval was not recorded" in response.json()["detail"]
    assert test_client.get(f"/runs/{run_id}").json()["approvals"] == []


def test_the_validity_report_carries_the_per_arm_flow_it_rests_on(test_client) -> None:
    """A verdict without its accounting cannot be checked by the reader it is meant to convince."""
    for item in ("t1", "t2"):
        test_client.post("/runs", json=_payload(tenant="flowing", item=item, arm="a"))
        test_client.post(
            "/runs",
            json=_payload(tenant="flowing", item=item, arm="b", status="timeout"),
        )

    report = test_client.get(
        "/runs/validity/report", params={"tenant": "flowing"}
    ).json()

    assert [(f["arm"], f["assessed"], f["analysed"]) for f in report["flow"]] == [
        ("a", 2, 2),
        ("b", 2, 0),
    ]
    assert report["flow"][1]["excluded"] == {"timeout": 2}


def _export(test_client, tenant):
    response = test_client.get("/runs/export", params={"tenant": tenant})
    lines = [line for line in response.text.splitlines() if line.strip()]
    return response, json.loads(lines[0]), [json.loads(line) for line in lines[1:]]


def test_a_tenant_can_take_its_whole_corpus_in_one_request(test_client) -> None:
    """The Data Act's switching right needs a way out that does not go through us."""
    for item in ("task-1", "task-2"):
        test_client.post("/runs", json=_payload(item=item, tenant="leaving"))
    test_client.post("/runs", json=_payload(item="task-3", tenant="staying"))

    response, manifest, records = _export(test_client, "leaving")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/x-ndjson")
    assert manifest["tenant"] == "leaving" and manifest["records"] == 2
    assert [r["record"]["item"] for r in records] == ["task-1", "task-2"]
    assert all(r["record"]["tenant"] == "leaving" for r in records)


def test_the_manifest_counts_what_follows_so_a_truncated_file_is_visible(
    test_client,
) -> None:
    test_client.post("/runs", json=_payload(item="task-1", tenant="counted"))

    _, manifest, records = _export(test_client, "counted")

    assert manifest["records"] == len(records)


def test_an_exported_run_can_be_written_back(test_client) -> None:
    """The export is in the shape the write path accepts, which is what makes it portable."""
    test_client.post(
        "/runs",
        json=_payload(
            item="task-1",
            tenant="portable",
            messages=[{"role": "user", "content": "hi"}],
        ),
    )

    _, _, records = _export(test_client, "portable")
    replayed = test_client.post("/runs", json=records[0]["record"])

    assert replayed.status_code == 201
    assert replayed.json()["messages"] == [{"role": "user", "content": "hi"}]


def test_an_exported_run_keeps_every_field_a_reader_would_judge_it_by(
    test_client,
) -> None:
    """Portable in shape is not portable in evidence.

    A corpus that survives the move with its transcript but without its scorer, its instrument
    or who it acted for is worse than one that does not move at all: it still reads like a
    corpus. The test above proves the export is the write path's shape; this one proves the
    fields that decide whether a run may be cited come through unchanged.
    """
    judged_by = (
        "resolved",
        "label_source",
        "degraded",
        "instrument",
        "principal",
        "classification",
        "isolation_tier",
        "redaction",
        "disclosure",
        "content_marking",
        "approvals",
        "status",
        "code_revision",
        "component_versions",
        "arm_fingerprint",
        "model",
        "endpoint",
        "precision",
    )
    created = test_client.post(
        "/runs",
        json=_payload(
            tenant="evidence",
            code_revision="deadbee",
            component_versions={"surf-agentic-base": "0.7.0"},
            arm_fingerprint="ff00ff",
            model="m",
            endpoint="https://example.org/v1",
            precision="bf16",
            principal="urn:person:1",
            classification="personal",
            isolation_tier="isolated",
            redaction="patterns+gliner",
            disclosure="channel-notice",
            content_marking="c2pa:abc",
            resolved=True,
            label_source=LabelSource.OFFICIAL_HARNESS.value,
            instrument="official",
        ),
    ).json()

    _, _, records = _export(test_client, "evidence")
    record = records[0]["record"]
    replayed = test_client.post("/runs", json=record).json()

    assert [f for f in judged_by if f not in record] == []
    assert {f: replayed[f] for f in judged_by} == {f: created[f] for f in judged_by}


def test_an_exported_run_says_which_run_it_is_and_when_in_utc(test_client) -> None:
    """Without the id and the time an export cannot answer what ran when, and a replay would
    stamp every run with the moment it was replayed."""
    created = test_client.post("/runs", json=_payload(tenant="dated")).json()

    _, _, records = _export(test_client, "dated")

    assert records[0]["run_id"] == created["run_id"]
    assert records[0]["created_at"].endswith(("+00:00", "Z"))
    assert (
        test_client.get(f"/runs/{created['run_id']}")
        .json()["created_at"]
        .endswith(("+00:00", "Z"))
    )


def test_a_tenant_named_outside_latin_1_can_still_export(test_client) -> None:
    """HTTP headers carry Latin-1; the filename used to go into one as written, and the export
    answered 500 for a tenant with an accent in its name."""
    test_client.post("/runs", json=_payload(tenant="équipe-ñ", item="t1"))

    response, manifest, rows = _export(test_client, "équipe-ñ")

    assert response.status_code == 200
    assert (manifest["records"], len(rows)) == (1, 1)
    disposition = response.headers["content-disposition"]
    assert "filename*=UTF-8''%C3%A9quipe-%C3%B1-runs.ndjson" in disposition
    assert 'filename="_quipe-_-runs.ndjson"' in disposition
    assert disposition.isascii()


def test_a_tenant_with_nothing_recorded_exports_an_empty_corpus(test_client) -> None:
    response, manifest, records = _export(test_client, "nobody")

    assert response.status_code == 200
    assert manifest["records"] == 0 and records == []


def _insert_scorerless_labelled_row(engine, tenant: str) -> str:
    """A stored row the create route would refuse: an outcome with no scorer named.

    Written straight to the database, as the old /label route could before it applied the
    create rule, so the consumers' tolerance is tested against the row itself and not
    against any route.
    """
    from sqlmodel import Session

    from agentic_base.domain.run_record import LabelSource, RunRecord

    record = RunRecord(
        tenant=tenant,
        code_revision="abc1234",
        item="poisoned",
        resolved=True,
        label_source=LabelSource.UNLABELLED,
        messages=[{"role": "user", "content": "kept"}],
    )
    with Session(engine) as session:
        session.add(record)
        session.commit()
        session.refresh(record)
    return record.run_id


def test_an_export_skips_a_stored_scorerless_label_with_a_warning(
    engine, test_client, caplog
) -> None:
    import logging

    test_client.post("/runs", json=_payload(tenant="poisoned-export", item="good"))
    bad = _insert_scorerless_labelled_row(engine, "poisoned-export")

    with caplog.at_level(logging.WARNING, logger="agentic_base.domain.run_record"):
        response, manifest, records = _export(test_client, "poisoned-export")

    assert response.status_code == 200
    assert manifest["records"] == 1 == len(records)
    assert [r["record"]["item"] for r in records] == ["good"]
    assert any(bad in message for message in caplog.messages)


def test_provenance_of_a_stored_scorerless_label_answers_rather_than_crashing(
    engine, test_client
) -> None:
    bad = _insert_scorerless_labelled_row(engine, "poisoned-prov")

    response = test_client.get(f"/runs/{bad}/provenance")

    assert response.status_code == 422
    assert "scorer" in response.json()["detail"]


def test_a_run_claiming_an_erasure_beside_its_content_is_refused(test_client) -> None:
    """The claim used to exempt the run from retention forever, transcript and all."""
    response = test_client.post(
        "/runs",
        json=_payload(
            messages=[{"role": "user", "content": "kept"}],
            extra={"erasure": True},
        ),
    )

    assert response.status_code == 422
    assert "erasure" in response.json()["detail"]


def test_a_replayed_export_of_an_erased_run_is_accepted_and_stays_erased(
    test_client,
) -> None:
    response = test_client.post(
        "/runs",
        json=_payload(
            extra={
                "erasure": {
                    "at": "2026-01-02T03:04:05+00:00",
                    "reason": "the person asked",
                    "fields": ["system_prompt", "messages", "principal", "approvals"],
                }
            },
        ),
    )

    assert response.status_code == 201, response.text
    assert response.json()["erased_at"] == "2026-01-02T03:04:05Z"


def test_the_trace_conversation_and_sampling_come_back_and_the_chain_holds(
    test_client,
) -> None:
    fields = {
        "trace_id": "120bb1df40892f503418aafd635553d2",
        "conversation_id": "thread-9",
        "sampling": {"temperature": 0.0, "seed": 42},
        "finish_reasons": ["length"],
        "prompt_tokens": 1000,
        "cache_read_tokens": 800,
        "cache_creation_tokens": 100,
    }
    created = test_client.post(
        "/runs", json=_payload(tenant="joins", item="t-joins", **fields)
    ).json()

    fetched = test_client.get(f"/runs/{created['run_id']}").json()
    integrity = test_client.get("/runs/integrity", params={"tenant": "joins"}).json()

    assert {k: fetched[k] for k in fields} == {
        **fields,
        "sampling": {"temperature": 0.0, "top_p": None, "max_tokens": None, "seed": 42},
    }
    assert integrity["intact"] is True
