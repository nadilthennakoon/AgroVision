import json
from base64 import b64encode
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
from backend.app.operations import clerk_auth, coordination
from backend.app.operations.db import Base, Job, OfficerRoster, User, identifier
from backend.app.operations.evaluation import REVISION, compare, judge_input, run_scenario
from backend.app.operations.settings import Settings
from backend.app.operations.worker import Worker, claim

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
        sandbox_email_enabled=True,
        callback_key="test-callback",
    )
    app = create_app(release=tmp_path / "missing", settings=settings)
    factory = app.state.db_sessions
    Base.metadata.create_all(factory.kw["bind"])
    with factory.begin() as db:
        for name, role in [("farmer", "farmer"), ("other", "farmer"), ("officer", "officer")]:
            db.add(User(
                email=f"{name}@example.invalid", name=name, role=role, clerk_user_id=f"user_{name}"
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


def report(client, headers, key, text="Spots appeared yesterday", *, demo=False):
    image = BytesIO()
    Image.new("RGB", (64, 64), "green").save(image, format="PNG")
    return client.post(
        "/api/v1/incidents",
        headers={**headers, "Idempotency-Key": key},
        files={"image": ("sample.png", image.getvalue(), "image/png")},
        data={"crop": "Tomato", "symptoms": text, "sandbox_demo": str(demo).lower()},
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


def test_choreo_callback_replay_and_one_time_email_authorization(portal, signing_key):
    farmer, _, _, factory, officer_id, _ = portal
    farmer_token = sign_in(farmer, "farmer", signing_key)
    incident = report(farmer, farmer_token, "test-email-case", demo=True).json()["id"]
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
            select(Job).where(Job.incident_id == incident, Job.kind == "sandbox_email")
        )
        assert email
        for job in db.scalars(select(Job).where(Job.id != email.id)):
            job.status = "done"
    lease = claim(factory)
    permit = {"incident_id": incident, "operation_id": lease.id, "lease_token": lease.token}
    assert (
        farmer.post(
            base + "/email-authorization",
            headers=auth,
            json={**permit, "lease_token": identifier()},
        ).status_code
        == 409
    )
    assert farmer.post(base + "/email-authorization", headers=auth, json=permit).status_code == 200
    assert farmer.post(base + "/email-authorization", headers=auth, json=permit).status_code == 409


def test_clerk_webhooks_sync_default_role_updates_and_deletion(portal, signing_key):
    client, _, _, factory, _, _ = portal
    headers = bearer(signing_key, "new")
    path = "/api/v1/session"
    profile = {
        "id": "user_new", "first_name": "New", "last_name": "Farmer",
        "primary_email_address_id": "id_primary",
        "email_addresses": [{"id": "id_primary", "email_address": "farmer@example.invalid"}],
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
    assert farmer["role"] == "farmer" and farmer["sandbox_demo"] is True
    assert farmer["id"] != client.get(path, headers=bearer(signing_key, "farmer")).json()["id"]
    promoted = {**profile, "public_metadata": {"role": "officer"}, "updated_at": 200}
    assert deliver(client, "user.updated", promoted).status_code == 204
    assert deliver(client, "user.created", profile).status_code == 204
    officer = client.get(path, headers=headers).json()
    assert officer["id"] == farmer["id"]
    assert officer["role"] == "officer" and officer["sandbox_demo"] is False
    assert report(client, headers, "officer-denied", demo=True).status_code == 403
    assert deliver(client, "user.updated", {**profile, "updated_at": 300}).status_code == 204
    assert client.get(path, headers=headers).json()["role"] == "farmer"
    assert deliver(client, "user.deleted", {"id": profile["id"]}).status_code == 204
    assert deliver(client, "user.updated", {**promoted, "updated_at": 400}).status_code == 204
    assert client.get(path, headers=headers).status_code == 403
    with factory() as db:
        user = db.get(User, farmer["id"])
        assert user.clerk_deleted and user.email is None


def test_sandbox_email_is_deduplicated_per_farmer(portal, signing_key):
    farmer, _, other, factory, officer_id, _ = portal
    auth = {"Authorization": "Bearer test-callback"}
    first_headers = sign_in(farmer, "farmer", signing_key)
    second_headers = sign_in(other, "other", signing_key)
    for client, headers, key in [
        (farmer, first_headers, "farmer-first"),
        (farmer, first_headers, "farmer-second"),
        (other, second_headers, "other-first"),
    ]:
        created = report(client, headers, key, demo=True)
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
        assert len(db.scalars(select(Job).where(Job.kind == "sandbox_email")).all()) == 2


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


def test_native_gateway_structured_outputs_and_scoped_tool_call(monkeypatch):
    incident_id = identifier()
    calls = []

    def gateway(request):
        assert request.url.path == "/openai-proxy/chat/completions"
        assert request.headers["X-API-Key"] == "test-gateway-key"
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
    observations = []
    draft = coordination.coordinate(
        incident_id, {"crop": "Tomato", "symptoms": "Spots"}, None, observations.append, live=True
    )
    assert draft.review_priority == "needs_attention"
    assert len(calls) == 2
    assert {"kind": "tool", "name": "get_prediction_details", "outcome": "denied"} in observations
