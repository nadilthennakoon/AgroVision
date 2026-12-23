import hmac
import re
import secrets
from datetime import timedelta
from hashlib import sha256
from io import BytesIO
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import APIRouter, Depends, File, Form, Header, Request, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from ..inference.images import UPLOAD_BYTES, ImageError, load_rgb
from . import cases
from .cases import CaseError
from .db import (
    Assignment,
    Attachment,
    Event,
    Incident,
    InformationRequest,
    Job,
    LoginSession,
    Notification,
    PredictionRecord,
    User,
    Verification,
    now,
)

router = APIRouter(prefix="/api/v1")
PASSWORDS = PasswordHasher()
DUMMY_PASSWORD = PASSWORDS.hash(secrets.token_urlsafe(32))
COOKIE = "agrovision_session"
SESSION_SECONDS = 8 * 60 * 60
EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+\Z")


def database(request: Request):
    factory = request.app.state.db_sessions
    if factory is None:
        raise CaseError(503, "database_unavailable", "Incident management is unavailable.")
    with factory() as session:
        yield session


DB = Annotated[Session, Depends(database)]


def same_origin(request: Request):
    origin = request.headers.get("origin")
    if request.headers.get("sec-fetch-site") == "cross-site" or (
        origin
        and (
            urlsplit(origin).netloc != request.headers.get("host")
            or urlsplit(origin).scheme not in {"http", "https"}
        )
    ):
        raise CaseError(403, "invalid_origin", "This request must come from AgroVision.")


def session_user(request: Request, db: DB):
    token = request.cookies.get(COOKIE, "")
    entry = (
        db.scalar(
            select(LoginSession).where(
                LoginSession.digest == sha256(token.encode()).hexdigest(),
                LoginSession.expires_at > now(),
            )
        )
        if token
        else None
    )
    user = db.get(User, entry.user_id) if entry else None
    if not user or not user.active:
        raise CaseError(401, "sign_in_required", "Sign in to continue.")
    return user, entry


def write_user(request: Request, current: Annotated[tuple, Depends(session_user)]):
    same_origin(request)
    user, entry = current
    csrf = request.headers.get("x-csrf-token", "")
    if not hmac.compare_digest(csrf.encode(), entry.csrf.encode()):
        raise CaseError(403, "invalid_session_request", "Refresh your session and try again.")
    return user, entry


Current = Annotated[tuple, Depends(session_user)]
Writer = Annotated[tuple, Depends(write_user)]


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Credentials(Body):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)


class Registration(Credentials):
    password: str = Field(min_length=12, max_length=128)
    name: str = Field(min_length=1, max_length=80)
    invite_code: str = Field(min_length=1, max_length=128)


def identity(request, user, entry):
    settings = request.app.state.settings
    return {
        "id": user.id,
        "name": user.name,
        "role": user.role,
        "csrf": entry.csrf,
        "sandbox_demo": settings.mode == "live" and user.email == settings.sandbox_farmer,
    }


def login(request, response, db, user):
    token = secrets.token_urlsafe(32)
    prior_token = request.cookies.get(COOKIE)
    if prior_token:
        previous = db.get(LoginSession, sha256(prior_token.encode()).hexdigest())
        if previous:
            db.delete(previous)
    entry = LoginSession(
        digest=sha256(token.encode()).hexdigest(),
        user_id=user.id,
        csrf=secrets.token_urlsafe(32),
        expires_at=now() + timedelta(seconds=SESSION_SECONDS),
    )
    db.add(entry)
    db.commit()
    response.set_cookie(
        COOKIE,
        token,
        max_age=SESSION_SECONDS,
        httponly=True,
        samesite="lax",
        secure=request.app.state.settings.secure_cookies,
        path="/api/",
    )
    response.headers["Cache-Control"] = "no-store"
    return identity(request, user, entry)


@router.get("/session")
def current_session(request: Request, response: Response, current: Current):
    response.headers["Cache-Control"] = "no-store"
    return identity(request, *current)


@router.post("/session")
def sign_in(data: Credentials, request: Request, response: Response, db: DB):
    same_origin(request)
    user = db.scalar(select(User).where(User.email == data.email.strip().lower()))
    try:
        PASSWORDS.verify(user.password if user else DUMMY_PASSWORD, data.password)
        valid = user and user.active
    except VerifyMismatchError:
        valid = False
    if not valid:
        raise CaseError(401, "invalid_credentials", "The email or password did not match.")
    if PASSWORDS.check_needs_rehash(user.password):
        user.password = PASSWORDS.hash(data.password)
    return login(request, response, db, user)


@router.post("/register", status_code=201)
def register(data: Registration, request: Request, response: Response, db: DB):
    same_origin(request)
    expected = request.app.state.settings.invite_code
    if not expected or not hmac.compare_digest(expected.encode(), data.invite_code.encode()):
        raise CaseError(403, "invite_required", "Registration requires a valid demo invite.")
    if not EMAIL.fullmatch(data.email.strip()) or not data.name.strip():
        raise CaseError(422, "invalid_email", "Use a valid email address.")
    user = User(
        email=data.email.strip().lower(),
        name=data.name.strip(),
        role="farmer",
        password=PASSWORDS.hash(data.password),
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        raise CaseError(409, "account_unavailable", "This account cannot be created.") from None
    return login(request, response, db, user)


@router.delete("/session", status_code=204)
def sign_out(request: Request, response: Response, db: DB, current: Writer):
    db.delete(current[1])
    db.commit()
    response.delete_cookie(
        COOKIE,
        path="/api/",
        httponly=True,
        samesite="lax",
        secure=request.app.state.settings.secure_cookies,
    )


def summary(row):
    return {
        "id": row.id,
        "crop": row.crop,
        "state": row.state,
        "version": row.version,
        "created_at": row.created_at,
    }


@router.get("/incidents")
def incident_list(db: DB, current: Current, offset: int = 0):
    user = current[0]
    query = select(Incident)
    if user.role == "officer":
        query = query.join(Assignment).where(
            Assignment.officer_id == user.id, Assignment.ended_at.is_(None)
        )
    else:
        query = query.where(Incident.farmer_id == user.id)
    rows = db.scalars(
        query.order_by(Incident.created_at.desc(), Incident.id).offset(max(0, offset)).limit(51)
    ).all()
    items = [summary(row) for row in rows[:50]]
    if user.role == "officer":
        for item, row in zip(items, rows, strict=False):
            item["priority"] = (row.coordination or {}).get("review_priority")
    return {"items": items, "has_more": len(rows) > 50}


@router.post("/incidents", status_code=201)
def submit_incident(
    request: Request,
    response: Response,
    db: DB,
    current: Writer,
    image: Annotated[list[UploadFile], File()],
    key: Annotated[str, Header(alias="Idempotency-Key", min_length=8, max_length=80)],
    crop: Annotated[str, Form(min_length=1, max_length=80)],
    symptoms: Annotated[str, Form(min_length=1, max_length=2500)],
    location: Annotated[str, Form(max_length=120)] = "",
    consent: Annotated[bool, Form()] = False,
    sandbox_demo: Annotated[bool, Form()] = False,
):
    user = current[0]
    if user.role != "farmer":
        raise CaseError(403, "farmer_required", "Only a farmer account can submit an incident.")
    if not crop.strip() or not symptoms.strip() or (location.strip() and not consent):
        raise CaseError(
            422, "invalid_incident", "Enter crop and symptoms, and consent if adding location."
        )
    settings = request.app.state.settings
    if sandbox_demo and (settings.mode != "live" or user.email != settings.sandbox_farmer):
        raise CaseError(
            403, "sandbox_unavailable", "This account cannot mark a sandbox email case."
        )
    try:
        if len(image) != 1:
            raise CaseError(422, "invalid_image_count", "Provide one image.")
        data = image[0].file.read(UPLOAD_BYTES + 1)
        incident, created = cases.submit(
            db,
            settings.attachments,
            user,
            key,
            crop.strip(),
            symptoms.strip(),
            location.strip() or None,
            consent,
            sandbox_demo,
            data,
        )
    except ImageError as exc:
        raise CaseError(exc.status, exc.code, str(exc)) from None
    finally:
        for entry in image:
            entry.file.close()
    response.status_code = 201 if created else 200
    return summary(incident)


@router.get("/incidents/{incident_id}")
def incident_detail(incident_id: UUID, db: DB, current: Current):
    user = current[0]
    officer = user.role == "officer"
    incident = cases.incident_for(db, str(incident_id), user)
    attachments = db.scalars(select(Attachment).where(Attachment.incident_id == incident.id)).all()
    history = select(Event).where(Event.incident_id == incident.id).order_by(Event.id)
    if not officer:
        history = history.where(Event.kind.in_((
            "submitted", "assigned", "review_started", "information_requested", "information_answered",
            "resolved", "rejected", "closed", "assignment_delayed",
        )))
    events = db.scalars(history).all()
    requests = db.scalars(
        select(InformationRequest)
        .where(
            InformationRequest.incident_id == incident.id,
        )
        .order_by(InformationRequest.created_at)
    ).all()
    prediction = db.get(PredictionRecord, incident.id) if officer else None
    decision = db.scalar(select(Verification).where(Verification.incident_id == incident.id))
    return {
        **summary(incident),
        "symptoms": incident.symptoms,
        "location": incident.location,
        "attachments": [item.id for item in attachments],
        "history": [{"kind": e.kind, "created_at": e.created_at} for e in events],
        "requests": [
            {"id": e.id, "question": e.question, "response": e.response, "created_at": e.created_at}
            for e in requests
        ],
        "prediction_status": (prediction.status if prediction else "unavailable") if officer else None,
        "prediction": prediction.result if prediction else None,
        "coordination": incident.coordination if officer else None,
        "coordination_status": incident.coordination_status if officer else None,
        "verification": {
            "decision": decision.decision,
            "guidance": decision.guidance,
            "created_at": decision.created_at,
        }
        if decision
        else None,
    }


@router.get("/incidents/{incident_id}/attachments/{attachment_id}")
def attachment(incident_id: UUID, attachment_id: UUID, request: Request, db: DB, current: Current):
    incident = cases.incident_for(db, str(incident_id), current[0])
    item = db.get(Attachment, str(attachment_id))
    if not item or item.incident_id != incident.id:
        raise CaseError(404, "attachment_not_found", "The attachment is unavailable.")
    try:
        image = load_rgb(request.app.state.settings.attachments / item.object_key)
    except (ImageError, OSError):
        raise CaseError(404, "attachment_not_found", "The attachment is unavailable.") from None
    image.thumbnail((1600, 1600))
    image.info.clear()
    buffer = BytesIO()
    image.save(buffer, format="JPEG", quality=88)
    return Response(
        buffer.getvalue(),
        media_type="image/jpeg",
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


class Action(Body):
    version: int = Field(ge=1)
    action: Literal["start", "request", "reply", "resolve", "close"]
    message: str | None = Field(default=None, min_length=1, max_length=2500)
    request_id: UUID | None = None
    decision: Literal["verified", "rejected"] | None = None


@router.post("/incidents/{incident_id}/actions")
def incident_action(incident_id: UUID, data: Action, db: DB, current: Writer):
    if (
        (data.action in {"request", "reply", "resolve"} and not data.message)
        or (data.action == "reply" and not data.request_id)
        or (data.action == "resolve" and not data.decision)
    ):
        raise CaseError(422, "invalid_action", "Complete the required fields for this action.")
    user = current[0]
    incident = cases.incident_for(db, str(incident_id), user, lock=True)
    cases.apply_action(
        db,
        incident,
        user,
        data.version,
        data.action,
        data.message,
        str(data.request_id) if data.request_id else None,
        data.decision,
    )
    db.commit()
    return summary(incident)


@router.get("/notifications")
def notifications(db: DB, current: Current):
    notices = db.scalars(
        select(Notification)
        .where(Notification.recipient_id == current[0].id)
        .order_by(Notification.created_at.desc())
        .limit(50)
    )
    return {
        "items": [
            {
                "id": n.id,
                "incident_id": n.incident_id,
                "kind": n.kind,
                "created_at": n.created_at,
                "seen": n.seen,
            }
            for n in notices
        ]
    }


@router.post("/notifications/{notice_id}/read", status_code=204)
def mark_read(notice_id: UUID, db: DB, current: Writer):
    result = db.execute(
        update(Notification)
        .where(Notification.id == str(notice_id), Notification.recipient_id == current[0].id)
        .values(seen=True)
    )
    if not result.rowcount:
        raise CaseError(404, "notification_not_found", "The notification is unavailable.")
    db.commit()


class AssignmentResult(Body):
    operation_id: UUID
    incident_id: UUID
    officer_id: UUID


def require_choreo(request):
    settings = request.app.state.settings
    key = request.headers.get("authorization", "").removeprefix("Bearer ")
    if (
        settings.mode != "live"
        or not settings.callback_key
        or not hmac.compare_digest(
            key.encode(),
            settings.callback_key.encode(),
        )
    ):
        raise CaseError(403, "integration_denied", "The integration is not authorized.")


@router.post("/internal/workflow/assignment")
def choreo_assignment(data: AssignmentResult, request: Request, db: DB):
    require_choreo(request)
    row = cases.assign(db, str(data.operation_id), str(data.incident_id), str(data.officer_id))
    db.commit()
    return {"assignment_id": row.id}


class EmailAuthorization(Body):
    operation_id: UUID
    incident_id: UUID
    lease_token: UUID


@router.post("/internal/workflow/email-authorization")
def authorize_email(data: EmailAuthorization, request: Request, db: DB):
    require_choreo(request)
    job = db.scalar(
        select(Job)
        .where(
            Job.id == str(data.operation_id),
            Job.incident_id == str(data.incident_id),
            Job.kind == "sandbox_email",
            Job.status == "running",
            Job.lease_token == str(data.lease_token),
            Job.lease_until > now(),
        )
        .with_for_update()
    )
    if (
        not job
        or job.external_started_at
        or not db.scalar(cases.active_assignment(str(data.incident_id)))
    ):
        raise CaseError(409, "email_unavailable", "This email operation cannot be dispatched.")
    job.external_started_at = now()
    db.commit()
    return {"authorized": True}


@router.get("/ready")
def ready(request: Request, db: DB):
    try:
        db.scalar(select(User.id).limit(1))
    except SQLAlchemyError:
        raise CaseError(503, "database_unavailable", "The incident store is unavailable.") from None
    model = request.app.state.predictor
    return {
        "status": "ready",
        "model": "ready" if model else "unavailable",
        "model_version": model.metadata.model_version if model else None,
        "fixture": model.metadata.fixture if model else None,
        "mode": request.app.state.settings.mode,
    }
