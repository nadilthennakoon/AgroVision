import argparse
import logging
from dataclasses import dataclass
from datetime import timedelta
from hashlib import sha256
from os import getenv
from pathlib import Path
from time import monotonic, sleep
from urllib.parse import urlsplit

import httpx
import torch
from openai import OpenAIError
from sqlalchemy import and_, or_, select
from sqlalchemy.exc import OperationalError

from ..inference.images import ImageError
from ..inference.release import Predictor, verify_release
from ..schemas import Prediction
from .cases import CaseError, active_assignment, assign, assign_candidates, record
from .coordination import AGENT_VERSION, TOOL_VERSION, coordinate, safe_facts
from .db import Attachment, Incident, Job, PredictionRecord, identifier, now, sessions_for
from .settings import Settings
from .telemetry import apply_observation, case_context, langfuse_client, observation

LOG = logging.getLogger(__name__)
MAX_ATTEMPTS = 4


class JobError(Exception):
    def __init__(self, code, *, terminal=False):
        super().__init__(code)
        self.code, self.terminal = code, terminal


@dataclass(frozen=True)
class Lease:
    id: str
    incident_id: str
    kind: str
    token: str
    attempt: int


def claim(sessions):
    with sessions.begin() as db:
        expired_email = db.scalars(
            select(Job)
            .where(
                Job.kind == "assignment_email",
                Job.status == "running",
                Job.lease_until <= now(),
            )
            .with_for_update(skip_locked=True)
        ).all()
        for job in expired_email:
            job.status, job.last_error = "uncertain", "worker_interrupted"
            job.lease_until = job.lease_token = None
        row = db.scalar(
            select(Job)
            .where(
                or_(
                    and_(Job.status == "pending", Job.available_at <= now()),
                    and_(
                        Job.status == "running",
                        Job.kind != "assignment_email",
                        Job.lease_until <= now(),
                    ),
                )
            )
            .order_by(Job.available_at, Job.id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if row is None:
            return None
        row.status = "running"
        row.attempts += 1
        row.lease_until = now() + timedelta(seconds=120)
        row.lease_token = identifier()
        return Lease(row.id, row.incident_id, row.kind, row.lease_token, row.attempts)


class Worker:
    def __init__(self, settings, sessions, predictor=None):
        self.settings, self.sessions, self.predictor = settings, sessions, predictor
        self.telemetry = langfuse_client(settings)

    def call_choreo(self, path, payload):
        settings = self.settings
        if not settings.choreo_key or urlsplit(settings.choreo_url).scheme != "https":
            raise JobError("choreo_not_configured", terminal=True)
        response = httpx.post(
            settings.choreo_url.rstrip("/") + path,
            json=payload,
            headers={settings.choreo_key_header: settings.choreo_key},
            timeout=15,
        )
        response.raise_for_status()
        return response.json()

    def run_assignment(self, lease):
        with self.sessions() as db:
            incident = db.get(Incident, lease.incident_id)
            prior = db.scalar(active_assignment(incident.id))
            if prior and prior.operation_id == lease.id:
                return
            candidates = assign_candidates(
                db, incident, single_officer_fallback=self.settings.single_officer_fallback
            )
        if not candidates:
            raise JobError("no_eligible_officer")
        if self.settings.mode == "live":
            self.call_choreo(
                "/assignments",
                {
                    "operation_id": lease.id,
                    "incident_id": lease.incident_id,
                    "candidates": candidates,
                },
            )
            with self.sessions() as db:
                assignment = db.scalar(active_assignment(lease.incident_id))
                if not assignment or assignment.operation_id != lease.id:
                    raise JobError("assignment_callback_missing")
        else:
            with self.sessions.begin() as db:
                assign(
                    db, lease.id, lease.incident_id, candidates[0],
                    single_officer_fallback=self.settings.single_officer_fallback,
                )

    def run_prediction(self, lease):
        if self.predictor is None:
            raise JobError("model_unavailable", terminal=True)
        with self.sessions() as db:
            entry = db.get(PredictionRecord, lease.incident_id)
            image = db.get(Attachment, entry.attachment_id)
        data = (self.settings.attachments / image.object_key).read_bytes()
        if sha256(data).hexdigest() != image.checksum:
            raise JobError("attachment_changed", terminal=True)
        return Prediction.model_validate(self.predictor.predict(data)).model_dump()

    def run_coordination(self, lease, observations):
        with self.sessions() as db:
            incident = db.get(Incident, lease.incident_id)
            prediction = db.get(PredictionRecord, lease.incident_id)
        draft = coordinate(
            incident.id,
            safe_facts(incident.crop, incident.symptoms),
            prediction.result,
            observations.append,
            live=self.settings.mode == "live",
        )
        return {**draft.model_dump(), "prompt_version": AGENT_VERSION, "mode": self.settings.mode}

    def run_email(self, lease):
        if self.settings.mode != "live":
            raise JobError("email_requires_live_mode", terminal=True)
        result = self.call_choreo(
            "/officerEmail",
            {
                "operation_id": lease.id,
                "incident_id": lease.incident_id,
                "lease_token": lease.token,
            },
        )
        if result.get("status") == "recipient_unavailable":
            raise JobError("officer_email_unavailable", terminal=True)
        if result.get("status") == "rejected":
            status = result.get("provider_status")
            code = (
                f"resend_http_{status}"
                if type(status) is int and 400 <= status < 500
                else "email_rejected"
            )
            raise JobError(code, terminal=True)
        message_id = result.get("message_id")
        if (
            result.get("status") != "sent"
            or not isinstance(message_id, str)
            or not 1 <= len(message_id) <= 128
        ):
            raise JobError("email_receipt_missing", terminal=True)
        with self.sessions() as db:
            if db.get(Job, lease.id).external_started_at is None:
                raise JobError("email_authorization_missing", terminal=True)
        return message_id

    def finish(self, lease, payload, failure):
        with self.sessions.begin() as db:
            job = db.scalar(
                select(Job)
                .where(Job.id == lease.id, Job.lease_token == lease.token)
                .with_for_update()
            )
            if not job:
                return "lease_lost"
            job.lease_until = job.lease_token = None
            if failure:
                job.last_error = failure.code
                if (
                    job.kind == "assignment_email"
                    and job.external_started_at
                    and not failure.code.startswith("resend_http_")
                ):
                    job.status = "uncertain"
                elif failure.terminal or job.attempts >= MAX_ATTEMPTS:
                    job.status = "failed"
                else:
                    job.status = "pending"
                    job.available_at = now() + timedelta(seconds=2**job.attempts)
                    return job.status
            else:
                job.status, job.last_error = "done", None
            incident = db.scalar(
                select(Incident).where(Incident.id == job.incident_id).with_for_update()
            )
            if job.kind == "assignment_email" and payload:
                job.provider_message_id = payload
            elif job.kind == "prediction":
                row = db.get(PredictionRecord, incident.id)
                row.status = "ready" if payload else "unavailable"
                row.result = payload
                row.model_version = payload["model_version"] if payload else None
                notes = db.scalar(
                    select(Job)
                    .where(Job.incident_id == incident.id, Job.kind == "coordination")
                    .with_for_update()
                )
                if notes is None:
                    db.add(Job(incident_id=incident.id, kind="coordination"))
                elif payload:
                    notes.status, notes.available_at = "pending", now()
                    notes.attempts, notes.last_error = 0, None
                    incident.coordination_status, incident.coordination = "pending", None
                record(db, incident, f"prediction_{row.status}", operation_id=job.id)
            elif job.kind == "coordination":
                incident.coordination = payload
                incident.coordination_status = "ready" if payload else "unavailable"
                record(db, incident, f"summary_{incident.coordination_status}", operation_id=job.id)
            elif job.kind == "assignment" and failure and incident.state == "submitted":
                record(db, incident, "assignment_delayed", operation_id=job.id)
            return job.status

    def run_once(self):
        lease = claim(self.sessions)
        if lease is None:
            return False
        kind = "agent" if lease.kind == "coordination" else "span"
        with (
            case_context(self.telemetry, lease.incident_id),
            observation(self.telemetry, kind, name=lease.kind) as span,
        ):
            self.process(lease, span)
        return True

    def process(self, lease, span):
        started = monotonic()
        observations, payload, failure = [], None, None
        try:
            if lease.attempt > MAX_ATTEMPTS:
                raise JobError("retry_budget_exhausted", terminal=True)
            if lease.kind == "assignment":
                self.run_assignment(lease)
            elif lease.kind == "prediction":
                payload = self.run_prediction(lease)
            elif lease.kind == "coordination":
                payload = self.run_coordination(lease, observations)
            elif lease.kind == "assignment_email":
                payload = self.run_email(lease)
            else:
                raise JobError("unknown_job", terminal=True)
        except JobError as error:
            failure = error
        except CaseError as error:
            failure = JobError(error.code)
        except (httpx.HTTPError, OpenAIError):
            failure = JobError("provider_unavailable")
        except (OSError, ImageError, RuntimeError, ValueError, KeyError):
            failure = JobError("execution_failed", terminal=lease.kind == "prediction")
        outcome = self.finish(lease, payload, failure)
        metadata = {
            "outcome": outcome,
            "attempt": lease.attempt,
            "mode": self.settings.mode,
            "operation_id": lease.id,
            "elapsed_ms": round((monotonic() - started) * 1000),
        }
        if failure:
            metadata["code"] = failure.code
        if lease.kind == "coordination":
            metadata["prompt_version"] = AGENT_VERSION
            metadata["tool_version"] = TOOL_VERSION
            if payload:
                metadata["review_priority"] = payload["review_priority"]
                metadata["has_follow_up_draft"] = bool(payload["proposed_question"])
        elif lease.kind == "prediction" and payload:
            metadata["model_version"] = payload["model_version"]
            metadata["uncertain"] = payload["uncertain"]
        if span:
            span.update(metadata=metadata, level="WARNING" if failure else "DEFAULT")
            for item in observations:
                apply_observation(self.telemetry, item)
        LOG.info(
            "workflow kind=%s operation=%s outcome=%s code=%s",
            lease.kind,
            lease.id,
            outcome,
            failure.code if failure else "ok",
        )


def load_predictor(path, *, allow_fixture):
    try:
        metadata, _ = verify_release(path)
        if metadata.fixture and not allow_fixture:
            LOG.error("workflow_fixture_rejected")
            return None
        torch.set_num_threads(4)
        return Predictor(metadata, path / "weights.pt")
    except (OSError, ValueError, KeyError, TypeError, RuntimeError):
        LOG.warning("workflow_model_unavailable")
        return None


def main():
    parser = argparse.ArgumentParser(description="Run queued AgroVision incident work")
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    settings = Settings.from_env()
    if not settings.database_url:
        raise SystemExit("Set AGROVISION_DATABASE_URL")
    release = Path(getenv("AGROVISION_RELEASE", "releases/current"))
    worker = Worker(
        settings,
        sessions_for(settings.database_url),
        load_predictor(release, allow_fixture=settings.mode == "local"),
    )
    while True:
        try:
            did_work = worker.run_once()
        except OperationalError:
            LOG.warning("workflow_database_unavailable")
            did_work = False
        if args.once:
            if worker.telemetry:
                worker.telemetry.flush()
            return
        if not did_work:
            sleep(1)


if __name__ == "__main__":
    main()
