import logging
from hashlib import sha256
from json import dumps
from pathlib import Path

from sqlalchemy import case, select
from sqlalchemy.exc import IntegrityError

from ..inference.images import load_rgb
from .db import (
    Assignment,
    Attachment,
    Event,
    Incident,
    InformationRequest,
    Job,
    Notification,
    OfficerRoster,
    PredictionRecord,
    User,
    Verification,
    identifier,
    now,
)

LOG = logging.getLogger(__name__)


class CaseError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code


def record(db, incident, kind, actor_id=None, recipients=(), operation_id=None):
    event = Event(
        incident_id=incident.id,
        actor_id=actor_id,
        operation_id=operation_id,
        kind=kind,
        case_version=incident.version,
    )
    db.add(event)
    db.flush()
    for recipient in set(recipients):
        db.add(
            Notification(
                event_id=event.id,
                incident_id=incident.id,
                recipient_id=recipient,
                kind=kind,
            )
        )


def active_assignment(incident_id):
    return select(Assignment).where(
        Assignment.incident_id == incident_id, Assignment.ended_at.is_(None)
    )


def incident_for(db, incident_id, user, *, lock=False):
    query = select(Incident).where(Incident.id == incident_id)
    if lock:
        query = query.with_for_update()
    incident = db.scalar(query)
    if incident and user.role == "farmer" and incident.farmer_id == user.id:
        return incident
    if (
        incident
        and user.role == "officer"
        and db.scalar(active_assignment(incident.id).where(Assignment.officer_id == user.id))
    ):
        return incident
    raise CaseError(404, "incident_not_found", "The incident is unavailable.")


def assign_candidates(db, incident, *, single_officer_fallback=False):
    crop = incident.crop.casefold()
    rows = db.scalars(
        select(OfficerRoster.officer_id)
        .join(User)
        .where(
            User.active.is_(True),
            User.role == "officer",
            OfficerRoster.crop.in_([crop, "*"]),
        )
        .order_by(
            case((OfficerRoster.crop == crop, 0), else_=1),
            OfficerRoster.priority,
            OfficerRoster.officer_id,
        )
    )
    candidates = list(dict.fromkeys(rows))
    if candidates or not single_officer_fallback:
        return candidates

    # An explicit crop restriction on the sole officer still applies.
    officers = db.scalars(
        select(User.id).where(User.active.is_(True), User.role == "officer").limit(2)
    ).all()
    if len(officers) != 1 or db.scalar(
        select(OfficerRoster.id).where(OfficerRoster.officer_id == officers[0]).limit(1)
    ):
        return []
    return list(officers)


def assign(db, operation_id, incident_id, officer_id, *, single_officer_fallback=False, notify_officer=False):
    workflow = db.get(Job, operation_id)
    if not workflow or workflow.kind != "assignment" or workflow.incident_id != incident_id:
        raise CaseError(404, "operation_not_found", "The assignment operation is unavailable.")
    incident = db.scalar(select(Incident).where(Incident.id == incident_id).with_for_update())
    assigned = db.scalar(active_assignment(incident.id))
    if assigned and assigned.operation_id == operation_id:
        if assigned.officer_id != officer_id:
            raise CaseError(
                409, "assignment_conflict", "This operation already assigned an officer."
            )
        return assigned
    if incident.state != "submitted" or officer_id not in assign_candidates(
        db, incident, single_officer_fallback=single_officer_fallback
    ):
        raise CaseError(
            409, "assignment_conflict", "The incident or officer is unavailable for assignment."
        )
    assigned = Assignment(incident_id=incident.id, officer_id=officer_id, operation_id=operation_id)
    db.add(assigned)
    incident.state = "assigned"
    incident.version += 1
    record(
        db,
        incident,
        "assigned",
        recipients=(officer_id, incident.farmer_id),
        operation_id=operation_id,
    )
    if notify_officer:
        db.add(Job(incident_id=incident.id, kind="assignment_email"))
    return assigned


def submit(db, storage: Path, farmer, key, crop, symptoms, location, consent, data):
    farmer_id = farmer.id
    checksum = sha256(data).hexdigest()
    fields = [crop, symptoms, location, consent]
    fingerprint = sha256(dumps([*fields, checksum]).encode()).hexdigest()
    same_key = select(Incident).where(
        Incident.farmer_id == farmer.id, Incident.submission_key == key
    )

    def compare(prior):
        # Older fingerprints included a boolean email preference before the checksum.
        if prior.fingerprint != fingerprint and not any(
            prior.fingerprint == sha256(dumps([*fields, flag, checksum]).encode()).hexdigest()
            for flag in (False, True)
        ):
            raise CaseError(409, "submission_conflict", "The submission key has already been used.")
        return prior, False

    prior = db.scalar(same_key)
    if prior:
        return compare(prior)
    load_rgb(data, upload=True)
    incident = Incident(
        farmer_id=farmer.id,
        submission_key=key,
        fingerprint=fingerprint,
        crop=crop,
        symptoms=symptoms,
        location=location,
        consent_at=now() if consent else None,
    )
    db.add(incident)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        prior = db.scalar(
            select(Incident).where(
                Incident.farmer_id == farmer_id,
                Incident.submission_key == key,
            )
        )
        if prior:
            return compare(prior)
        raise
    storage.mkdir(parents=True, exist_ok=True)
    object_key = identifier()
    file = storage / object_key
    stored = False
    try:
        with file.open("xb") as target:
            stored = True
            target.write(data)
        attachment = Attachment(
            incident_id=incident.id, object_key=object_key, size=len(data), checksum=checksum
        )
        db.add(attachment)
        db.flush()
        db.add(PredictionRecord(incident_id=incident.id, attachment_id=attachment.id))
        db.add_all(Job(incident_id=incident.id, kind=kind) for kind in ("assignment", "prediction"))
        record(db, incident, "submitted", actor_id=farmer.id)
    except Exception:
        db.rollback()
        if stored:
            try:
                file.unlink(missing_ok=True)
            except OSError:
                LOG.warning("attachment_cleanup_pending object_key=%s", object_key)
        raise
    # Retain the object if the commit outcome is unknown. A repeat can recover the saved case.
    db.commit()
    return incident, True


def apply_action(db, incident, user, version, action, message=None, request_id=None, decision=None):
    if incident.version != version:
        raise CaseError(409, "stale_case", "This case changed. Refresh it and try again.")
    target = {
        ("officer", "assigned", "start"): "under_review",
        ("officer", "under_review", "request"): "awaiting_farmer_information",
        ("farmer", "awaiting_farmer_information", "reply"): "under_review",
        ("officer", "under_review", "resolve"): "resolved"
        if decision == "verified"
        else "rejected",
        ("officer", "resolved", "close"): "closed",
        ("officer", "rejected", "close"): "closed",
    }.get((user.role, incident.state, action))
    if not target:
        raise CaseError(
            409, "invalid_transition", "That action is unavailable at this stage of review."
        )
    incident.state = target
    incident.version += 1
    recipients = ()
    event_kind = {
        "start": "review_started",
        "request": "information_requested",
        "reply": "information_answered",
        "resolve": target,
        "close": "closed",
    }[action]
    if action == "request":
        db.add(InformationRequest(incident_id=incident.id, officer_id=user.id, question=message))
        recipients = (incident.farmer_id,)
    elif action == "reply":
        entry = db.get(InformationRequest, request_id)
        if not entry or entry.incident_id != incident.id or entry.answered_at:
            raise CaseError(409, "request_unavailable", "This information request is unavailable.")
        entry.response, entry.answered_at = message, now()
        recipients = (entry.officer_id,)
    elif action == "resolve":
        db.add(
            Verification(
                incident_id=incident.id,
                officer_id=user.id,
                case_version=version,
                decision=decision,
                guidance=message,
            )
        )
        recipients = (incident.farmer_id,)
    record(db, incident, event_kind, actor_id=user.id, recipients=recipients)
