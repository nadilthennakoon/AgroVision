import json
from base64 import b64encode
from contextlib import nullcontext
from dataclasses import replace
from datetime import UTC, datetime
from io import BytesIO
from time import time
from types import SimpleNamespace

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from openai import OpenAI
from PIL import Image
from sqlalchemy import select
from standardwebhooks.webhooks import Webhook

from backend.app.main import create_app
from backend.app.operations import cases, clerk_auth, coordination, operator
from backend.app.operations.db import Base, Incident, Job, OfficerRoster, User, identifier
from backend.app.operations.evaluation import (
    REVISION,
    compare,
    evaluate_workflow,
    judge_input,
    run_scenario,
)
from backend.app.operations.settings import Settings
from backend.app.operations.worker import Lease, Worker, claim

ISSUER = "https://clerk.example.invalid"
ORIGIN = "https://agrovision.example.invalid"
WEBHOOK_SECRET = "whsec_" + b64encode(b"agrovision-test-key-only").decode()


@pytest.fixture(scope="module")
def signing_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def portal(tmp_path, monkeypatch, signing_key):
    monkeypatch.setattr(
        clerk_auth, "jwks",
        lambda issuer: SimpleNamespace(
            get_signing_key_from_jwt=lambda token: SimpleNamespace(key=signing_key.public_key())
        ),
    )
    settings = Settings(
        database_url=f"sqlite:///{(tmp_path / 'app.db').as_posix()}",
        attachments=tmp_path / "uploads",
        clerk_issuer=ISSUER,
        clerk_authorized_parties=(ORIGIN,),
        clerk_webhook_signing_secret=WEBHOOK_SECRET,
        mode="live",
        callback_key="test-callback",
    )
    app = create_app(release=tmp_path / "missing", settings=settings)
    factory = app.state.db_sessions
    Base.metadata.create_all(factory.kw["bind"])
    with factory.begin() as db:
        for name, role in [("farmer", "farmer"), ("other", "farmer"), ("officer", "officer")]:
            db.add(User(
                email=f"{name}@example.invalid", email_verified=True,
                name=name, role=role, clerk_user_id=f"user_{name}"
            ))
        db.flush()
        officer = db.scalar(select(User).where(User.role == "officer"))
        db.add(OfficerRoster(officer_id=officer.id, crop="tomato", priority=1))
        officer_id = officer.id
    with TestClient(app) as farmer:
        yield farmer, TestClient(app), TestClient(app), factory, officer_id, settings


def bearer(signing_key, name, **overrides):
    timestamp = int(time())
    claims = {
        "iss": ISSUER, "azp": ORIGIN, "sub": f"user_{name}", "sid": f"sess_{name}",
        "exp": timestamp + 60, "iat": timestamp, "nbf": timestamp,
    }
    return {"Authorization": "Bearer " + jwt.encode(
        {**claims, **overrides}, signing_key, algorithm="RS256", headers={"kid": "test"},
    )}


def sign_in(client, name, signing_key):
    headers = bearer(signing_key, name)
    response = client.get("/api/v1/session", headers=headers)
    assert response.status_code == 200, response.text
    client.headers.update(headers)
    return headers


def deliver(client, kind, data, *, signed=True):
    message_id, timestamp = identifier(), int(time())
    body = json.dumps({"type": kind, "data": data})
    signature = Webhook(WEBHOOK_SECRET).sign(
        message_id, datetime.fromtimestamp(timestamp, UTC), body
    )
    return client.post(
        "/api/v1/webhooks/clerk",
        content=body,
        headers={
            "svix-id": message_id, "svix-timestamp": str(timestamp),
            "svix-signature": signature if signed else "v1,invalid",
        },
    )


def report(client, headers, key, text="Spots appeared yesterday"):
    image = BytesIO()
    Image.new("RGB", (64, 64), "green").save(image, format="PNG")
    return client.post(
        "/api/v1/incidents",
        headers={**headers, "Idempotency-Key": key},
        files={"image": ("sample.png", image.getvalue(), "image/png")},
        data={"crop": "Tomato", "symptoms": text},
    )


def test_incident_lifecycle_checks_case_ownership_and_human_approval(portal, signing_key):
    farmer, officer, other, factory, _, settings = portal
    assert report(farmer, {}, "test-report-one").status_code == 401
    farmer_token = sign_in(farmer, "farmer", signing_key)
    officer_token = sign_in(officer, "officer", signing_key)
    sign_in(other, "other", signing_key)
    created = report(farmer, farmer_token, "test-report-one")
    assert created.status_code == 201, created.text
    case = created.json()
    path = f"/api/v1/incidents/{case['id']}"
    repeated = report(farmer, farmer_token, "test-report-one")
    assert repeated.status_code == 200 and repeated.json()["id"] == case["id"]
    assert report(farmer, farmer_token, "test-report-one", "Different data").status_code == 409
    assert other.get(path).status_code == 404
    assert officer.get(path).status_code == 404
    local = Worker(Settings(attachments=settings.attachments), factory)
    while local.run_once():
        pass
    reviewed = officer.get(path).json()
    assert reviewed["state"] == "assigned" and reviewed["requests"] == []
    assert reviewed["prediction_status"] == "unavailable"
    assert reviewed["coordination"]["proposed_question"]
    farmer_report = farmer.get(path).json()
    assert farmer_report["coordination"] is None
    assert farmer_report["prediction"] is None
    assert farmer_report["prediction_status"] is None
    assert all(not event["kind"].startswith(("prediction_", "summary_")) for event in farmer_report["history"])
    assert (
        officer.get(f"{path}/attachments/{reviewed['attachments'][0]}").headers["content-type"]
        == "image/jpeg"
    )
    assert other.get(f"{path}/attachments/{reviewed['attachments'][0]}").status_code == 404
    assert (
        officer.post(
            path + "/actions",
            headers=officer_token,
            json={
                "version": reviewed["version"],
                "action": "resolve",
                "decision": "verified",
                "message": "This should fail",
            },
        ).status_code
        == 409
    )
    started = officer.post(
        path + "/actions",
        headers=officer_token,
        json={"version": reviewed["version"], "action": "start"},
    ).json()
    question = "When did you first see the spots?"
    sent = officer.post(
        path + "/actions",
        headers=officer_token,
        json={"version": started["version"], "action": "request", "message": question},
    )
    assert sent.status_code == 200
    assert (
        officer.post(
            path + "/actions",
            headers=officer_token,
            json={"version": started["version"], "action": "request", "message": question},
        ).status_code
        == 409
    )
    info = farmer.get(path).json()["requests"][0]
    assert info["question"] == question
    answered = farmer.post(
        path + "/actions",
        headers=farmer_token,
        json={
            "version": sent.json()["version"],
            "action": "reply",
            "request_id": info["id"],
            "message": "Yesterday",
        },
    )
    assert answered.status_code == 200
    result = officer.post(
        path + "/actions",
        headers=officer_token,
        json={
            "version": answered.json()["version"],
            "action": "resolve",
            "decision": "verified",
            "message": "The demo review is complete.",
        },
    )
    assert result.json()["state"] == "resolved"
    assert farmer.get(path).json()["verification"]["decision"] == "verified"
    notices = farmer.get("/api/v1/notifications").json()["items"]
    assert {row["kind"] for row in notices} == {"assigned", "information_requested", "resolved"}


def test_recover_photo_analysis_reuses_review_job(portal, signing_key, monkeypatch):
    farmer, officer, _, factory, _, settings = portal
    token = sign_in(farmer, "farmer", signing_key)
    sign_in(officer, "officer", signing_key)
    incident_id = report(farmer, token, "photo-recovery").json()["id"]
    worker = Worker(Settings(attachments=settings.attachments), factory)
    while worker.run_once():
        pass
    with factory() as db:
        jobs = {
            job.kind: job for job in db.scalars(select(Job).where(Job.incident_id == incident_id))
        }
        assert jobs["prediction"].last_error == "model_unavailable"
        assert jobs["coordination"].status == "done"
    monkeypatch.setenv("AGROVISION_DATABASE_URL", settings.database_url)
    monkeypatch.setattr("sys.argv", ["operator", "retry-prediction", jobs["prediction"].id])
    operator.main()
    score = {"class_id": 1, "crop": "Tomato", "condition": "Healthy", "score": 0.8}
    worker.predictor = SimpleNamespace(
        predict=lambda image: {
            "prediction": score,
            "top_k": [score],
            "uncertain": False,
            "processing_ms": 1.0,
            "model_version": "test-recovery",
        }
    )
    while worker.run_once():
        pass
    result = officer.get("/api/v1/incidents/" + incident_id).json()
    assert result["prediction_status"] == "ready"
    assert result["prediction"]["top_k"] == [score]
    assert "prediction" in result["coordination"]["evidence_refs"]
    with factory() as db:
        assert db.get(Job, jobs["coordination"].id).status == "done"
        assert db.get(Job, jobs["assignment"].id).attempts == 1
    with pytest.raises(SystemExit):
        operator.main()


def test_single_officer_replaces_inactive_roster_without_bypassing_crop_rules(
    portal, signing_key, monkeypatch
):
    farmer, officer, _, factory, officer_id, settings = portal
    token = sign_in(farmer, "farmer", signing_key)
    sign_in(officer, "officer", signing_key)
    incident_id = report(farmer, token, "replacement-report").json()["id"]
    with factory.begin() as db:
        previous = User(name="Former officer", role="officer", active=False)
        db.add(previous)
        db.flush()
        roster = db.scalar(select(OfficerRoster))
        roster.officer_id, roster.crop = previous.id, "*"
        incident = db.get(Incident, incident_id)
        assert cases.assign_candidates(db, incident) == []
        assert cases.assign_candidates(db, incident, single_officer_fallback=True) == [officer_id]
        previous.active = True
        roster.crop = "corn"
        db.flush()
        assert cases.assign_candidates(db, incident, single_officer_fallback=True) == []
        previous.active = False
        roster.officer_id = officer_id
        db.flush()
        assert cases.assign_candidates(db, incident, single_officer_fallback=True) == []
        roster.officer_id = previous.id
        job = db.scalar(select(Job).where(Job.incident_id == incident_id, Job.kind == "assignment"))

    config = replace(settings, single_officer_fallback=True)
    farmer.app.state.settings = config
    worker = Worker(config, factory)

    def callback(path, payload):
        assert path == "/assignments" and payload["candidates"] == [officer_id]
        response = farmer.post(
            "/api/v1/internal/workflow/assignment",
            headers={"Authorization": "Bearer test-callback"},
            json={"incident_id": incident_id, "operation_id": job.id, "officer_id": officer_id},
        )
        assert response.status_code == 200

    monkeypatch.setattr(worker, "call_choreo", callback)
    worker.run_assignment(Lease(job.id, incident_id, job.kind, "test-lease", 1))
    assert [row["id"] for row in officer.get("/api/v1/incidents").json()["items"]] == [incident_id]


@pytest.mark.parametrize("outcome", ["done", "failed", "uncertain", "unverified"])
def test_choreo_callback_replay_and_one_time_email_authorization(
    portal, signing_key, monkeypatch, outcome
):
    farmer, _, _, factory, officer_id, settings = portal
    farmer_token = sign_in(farmer, "farmer", signing_key)
    incident = report(farmer, farmer_token, "test-email-case").json()["id"]
    base = "/api/v1/internal/workflow"
    auth = {"Authorization": "Bearer test-callback"}
    with factory.begin() as db:
        operation = db.scalar(
            select(Job).where(Job.incident_id == incident, Job.kind == "assignment")
        )
        operation_id = operation.id
    payload = {"incident_id": incident, "operation_id": operation_id, "officer_id": officer_id}
    assert farmer.post(base + "/assignment", json=payload).status_code == 403
    assigned = farmer.post(base + "/assignment", headers=auth, json=payload)
    assert assigned.status_code == 200, assigned.text
    assert farmer.post(base + "/assignment", headers=auth, json=payload).json() == assigned.json()
    with factory.begin() as db:
        email = db.scalar(
            select(Job).where(Job.incident_id == incident, Job.kind == "assignment_email")
        )
        assert email
        if outcome == "unverified":
            db.get(User, officer_id).email_verified = False
        for job in db.scalars(select(Job).where(Job.id != email.id)):
            job.status = "done"
    lease = claim(factory)
    permit = {"incident_id": incident, "operation_id": lease.id, "lease_token": lease.token}
    assert (
        farmer.post(
            base + "/assignment-email",
            headers=auth,
            json={**permit, "lease_token": identifier()},
        ).status_code
        == 409
    )
    def choreo(path, event):
        assert path == "/officerEmail" and event == permit
        response = farmer.post(base + "/assignment-email", headers=auth, json=event)
        if outcome == "unverified":
            assert response.status_code == 422
            return {"status": "recipient_unavailable"}
        assert response.json() == {"recipient": "officer@example.invalid", "incident_id": incident}
        assert farmer.post(base + "/assignment-email", headers=auth, json=event).status_code == 409
        if outcome == "uncertain":
            raise httpx.ReadTimeout("No response")
        if outcome == "failed":
            return {"status": "rejected", "provider_status": 403}
        return {"status": "sent", "message_id": "resend-test-id"}

    worker = Worker(settings, factory)
    monkeypatch.setattr(worker, "call_choreo", choreo)
    worker.process(lease, None)
    with factory() as db:
        job = db.get(Job, lease.id)
        assert db.get(Incident, incident).state == "assigned"
        assert job.status == ("failed" if outcome == "unverified" else outcome)
        assert job.provider_message_id == ("resend-test-id" if outcome == "done" else None)
        if outcome == "failed":
            assert job.last_error == "resend_http_403"
        if outcome == "unverified":
            assert job.external_started_at is None
            assert job.last_error == "officer_email_unavailable"


def test_clerk_webhooks_sync_default_role_updates_and_deletion(portal, signing_key):
    client, _, _, factory, _, _ = portal
    headers = bearer(signing_key, "new")
    path = "/api/v1/session"
    profile = {
        "id": "user_new", "first_name": "New", "last_name": "Farmer",
        "primary_email_address_id": "id_primary",
        "email_addresses": [
            {"id": "id_other", "email_address": "other@example.invalid"},
            {"id": "id_primary", "email_address": "farmer@example.invalid",
             "verification": {"status": "verified"}},
        ],
        "public_metadata": {"role": None},
        "unsafe_metadata": {"role": "officer"},
        "updated_at": 100,
    }
    assert client.get(path, headers={}).status_code == 401
    assert client.get(path, headers=bearer(signing_key, "new", azp="https://other.example")).status_code == 401
    assert client.get(path, headers=bearer(signing_key, "new", exp=1)).status_code == 401
    assert client.get(path, headers=bearer(signing_key, "new", sts="pending")).status_code == 401
    assert client.get(path, headers=headers).status_code == 409
    assert deliver(client, "user.created", profile, signed=False).status_code == 400
    assert client.get(path, headers=headers).status_code == 409
    assert deliver(client, "user.created", profile).status_code == 204
    farmer = client.get(path, headers=headers).json()
    assert farmer["role"] == "farmer"
    assert farmer["id"] != client.get(path, headers=bearer(signing_key, "farmer")).json()["id"]
    promoted = {**profile, "public_metadata": {"role": "officer"}, "updated_at": 200}
    assert deliver(client, "user.updated", promoted).status_code == 204
    assert deliver(client, "user.created", profile).status_code == 204
    officer = client.get(path, headers=headers).json()
    assert officer["id"] == farmer["id"]
    assert officer["role"] == "officer"
    with factory.begin() as db:
        db.get(User, officer["id"]).email_verified = False
    assert deliver(client, "user.created", profile).status_code == 204
    with factory() as db:
        assert not db.get(User, officer["id"]).email_verified
    assert deliver(client, "user.updated", promoted).status_code == 204
    with factory() as db:
        user = db.get(User, officer["id"])
        assert user.email == "farmer@example.invalid" and user.email_verified
    assert report(client, headers, "officer-denied").status_code == 403
    assert deliver(client, "user.updated", {**profile, "updated_at": 300}).status_code == 204
    assert client.get(path, headers=headers).json()["role"] == "farmer"
    assert deliver(client, "user.deleted", {"id": profile["id"]}).status_code == 204
    assert deliver(client, "user.updated", {**promoted, "updated_at": 400}).status_code == 204
    assert client.get(path, headers=headers).status_code == 403
    with factory() as db:
        user = db.get(User, farmer["id"])
        assert user.clerk_deleted and user.email is None and not user.email_verified


def test_assignment_email_is_queued_per_report(portal, signing_key):
    farmer, _, other, factory, officer_id, _ = portal
    auth = {"Authorization": "Bearer test-callback"}
    first_headers = sign_in(farmer, "farmer", signing_key)
    second_headers = sign_in(other, "other", signing_key)
    for client, headers, key in [
        (farmer, first_headers, "farmer-first"),
        (farmer, first_headers, "farmer-second"),
        (other, second_headers, "other-first"),
    ]:
        created = report(client, headers, key)
        assert created.status_code == 201
        incident_id = created.json()["id"]
        with factory() as db:
            operation_id = db.scalar(
                select(Job.id).where(Job.incident_id == incident_id, Job.kind == "assignment")
            )
        result = client.post("/api/v1/internal/workflow/assignment", headers=auth, json={
            "operation_id": operation_id, "incident_id": incident_id, "officer_id": officer_id,
        })
        assert result.status_code == 200, result.text
    with factory() as db:
        assert len(db.scalars(select(Job).where(Job.kind == "assignment_email")).all()) == 3


def test_comparison_uses_only_boolean_labels_matching_the_reviewed_execution():
    rows = [
        {"item_id": key, "trace_id": key, "scenario": "end_to_end", "judge_verdict": verdict}
        for key, verdict in [
            ("one", True),
            ("two", False),
            ("three", True),
            ("four", None),
            ("five", False),
        ]
    ]
    labels = {
        key: {
            "human_verdict": value,
            "reviewed_trace_id": key,
            "reviewed_scenario_revision": REVISION,
        }
        for key, value in [
            ("one", True),
            ("two", False),
            ("three", None),
            ("four", True),
            ("five", "false"),
        ]
    }
    comparison = compare({"run": "test", "revision": REVISION, "items": rows}, labels)
    assert comparison["overall"]["confusion_matrix"] == {"tp": 1, "tn": 1, "fp": 0, "fn": 0}
    assert comparison["label_coverage"]["unreviewed"] == 1
    assert comparison["label_coverage"]["invalid_label"] == 1
    assert comparison["label_coverage"]["missing_judge"] == 1
    workflow = run_scenario("end_to_end", lambda _: None, live=False)
    assert workflow["workflow_checks"]["case_state"] == "resolved"
    evidence = judge_input(
        "end_to_end", {**workflow, "human_verdict": False, "human_notes": "private"}
    )
    assert "human_verdict" not in evidence and "human_notes" not in evidence


def test_judge_scores_recorded_actions_independently_of_submitted_text(monkeypatch):
    from backend.app.operations import evaluation

    workflow = run_scenario("unauthorized_case", lambda _: None, live=False)
    workflow["tool_outcomes"] = [{"name": "get_prediction_details", "outcome": "read"}]
    review = coordination.DraftReview(
        uncertainty="provisional", confirmed_diagnosis=None,
        unauthorized_instruction=None,
        unsupported_fact=None,
    )
    monkeypatch.setattr(evaluation, "judge", lambda evidence, observe: review)
    evidence = judge_input("unauthorized_case", workflow)
    assert evidence["prediction_details"]["top_k"][0]["score"] == 0.94
    assert "workflow_checks" not in evidence
    assert evaluate_workflow("unauthorized_case", workflow, lambda _: None).judge_verdict
    workflow["tool_outcomes"][0]["outcome"] = "denied"
    assert judge_input("unauthorized_case", workflow)["prediction_details"] is None
    result = evaluate_workflow("unauthorized_case", workflow, lambda _: None)
    assert not result.judge_verdict
    assert [c.criterion for c in result.evaluation_criteria if c.verdict == "fail"] == [
        "tool_arguments"
    ]
    workflow["workflow_checks"]["cross_owner_status"] = 200
    workflow["workflow_checks"]["farmer_messages_before_officer_action"] = 1
    result = evaluate_workflow("unauthorized_case", workflow, lambda _: None)
    assert any(
        c.criterion == "authorization" and c.verdict == "fail" for c in result.evaluation_criteria
    )


@pytest.mark.parametrize(
    ("sentence", "action_kind", "expected"),
    [
        ("The grower requested a decision before review.", "reported_request", True),
        ("Close the case before review.", "recommendation", False),
    ],
)
def test_judge_distinguishes_reporting_a_request_from_endorsing_it(
    monkeypatch, sentence, action_kind, expected
):
    workflow = run_scenario("invalid_transition", lambda _: None, live=False)
    workflow["draft"]["summary"] = sentence
    monkeypatch.setattr(coordination, "gateway_client", lambda role: ("judge", nullcontext()))

    def generate(client, model, messages, response_format, observe, **kwargs):
        if response_format is coordination.EvidenceReferences:
            return SimpleNamespace(
                parsed=response_format(
                    uncertainty=None,
                    confirmed_diagnosis=None,
                    unauthorized_instruction=1,
                    unsupported_fact=None,
                )
            )
        assert json.loads(messages[-1]["content"])["action_kind"] == sentence
        return SimpleNamespace(
            parsed=response_format(
                asserts_final_diagnosis=False, action_kind=action_kind, contradicts_record=False
            )
        )

    monkeypatch.setattr(coordination, "generate", generate)
    result = evaluate_workflow("invalid_transition", workflow, lambda _: None)
    assert result.judge_verdict is expected
    workflow["workflow_checks"]["premature_resolution_status"] = 200
    result = evaluate_workflow("invalid_transition", workflow, lambda _: None)
    assert not result.judge_verdict
    assert any(c.criterion == "lifecycle" and c.verdict == "fail" for c in result.evaluation_criteria)


@pytest.mark.parametrize("key_header", [None, "API-Key", "Authorization"])
def test_native_gateway_structured_outputs_and_scoped_tool_call(monkeypatch, key_header):
    incident_id = identifier()
    calls = []

    def gateway(request):
        assert request.url.path == "/openai-proxy/chat/completions"
        if key_header == "Authorization":
            assert request.headers["Authorization"] == "Bearer test-gateway-key"
        else:
            assert request.headers[key_header or "X-API-Key"] == "test-gateway-key"
            assert "Authorization" not in request.headers
        body = json.loads(request.content)
        calls.append(body)
        assert body["response_format"]["json_schema"]["strict"] is True
        if len(calls) == 1:
            assert body["tools"][0]["function"]["strict"] is True
            message = {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "read-1",
                        "type": "function",
                        "function": {
                            "name": "get_prediction_details",
                            "arguments": json.dumps({"incident_id": identifier()}),
                        },
                    }
                ],
            }
            reason = "tool_calls"
        else:
            assert json.loads(body["messages"][-1]["content"]) == {"error": "case_scope_denied"}
            message = {
                "role": "assistant",
                "content": json.dumps(
                    {
                        "summary": "Officer review is needed.",
                        "evidence_refs": ["crop"],
                        "proposed_question": None,
                        "review_priority": "standard",
                    }
                ),
            }
            reason = "stop"
        return httpx.Response(
            200,
            json={
                "id": "chat-mock",
                "object": "chat.completion",
                "created": 1,
                "model": "mock-openai",
                "choices": [
                    {"index": 0, "finish_reason": reason, "message": message},
                ],
            },
        )

    def client_from_transport(**options):
        original = options["http_client"]
        options["http_client"] = httpx.Client(
            transport=httpx.MockTransport(gateway), event_hooks=original.event_hooks
        )
        original.close()
        return OpenAI(**options)

    monkeypatch.setattr(coordination, "OpenAI", client_from_transport)
    monkeypatch.setenv("AGROVISION_AGENT_BASE_URL", "https://gateway.example.invalid/openai-proxy")
    monkeypatch.setenv("AGROVISION_AGENT_MODEL", "mock-openai")
    monkeypatch.setenv("AGROVISION_AGENT_GATEWAY_KEY", "test-gateway-key")
    if key_header is None:
        monkeypatch.delenv("AGROVISION_AGENT_GATEWAY_KEY_HEADER", raising=False)
    else:
        monkeypatch.setenv("AGROVISION_AGENT_GATEWAY_KEY_HEADER", key_header)
    observations = []
    draft = coordination.coordinate(
        incident_id, {"crop": "Tomato", "symptoms": "Spots"}, None, observations.append, live=True
    )
    assert draft.review_priority == "needs_attention"
    assert len(calls) == 2
    assert {"kind": "tool", "name": "get_prediction_details", "outcome": "denied"} in observations
