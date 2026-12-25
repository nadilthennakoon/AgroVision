import argparse
from uuid import UUID

from sqlalchemy import select

from .db import Incident, Job, OfficerRoster, PredictionRecord, User, now, sessions_for
from .settings import Settings


def roster_entry(db, officer_id, crop, priority):
    entry = db.scalar(
        select(OfficerRoster).where(
            OfficerRoster.officer_id == officer_id, OfficerRoster.crop == crop
        )
    )
    if entry:
        entry.priority = priority
    else:
        db.add(OfficerRoster(officer_id=officer_id, crop=crop, priority=priority))


def main():
    parser = argparse.ArgumentParser(description="Manage the AgroVision roster and work queue")
    sub = parser.add_subparsers(dest="command", required=True)
    roster = sub.add_parser("roster", help="Route a crop to a synced Clerk officer")
    roster.add_argument("--officer", required=True, help="Clerk user ID")
    roster.add_argument("--crop", default="*", help="Crop name or * for fallback routing")
    roster.add_argument("--priority", type=int, default=100)
    status = sub.add_parser("status", help="Inspect the operation IDs and states for one incident")
    status.add_argument("incident_id", type=UUID)
    retry = sub.add_parser("retry-assignment", help="Retry an existing failed assignment operation")
    retry.add_argument("operation_id", type=UUID)
    prediction = sub.add_parser("retry-prediction", help="Retry a report after model recovery")
    prediction.add_argument("operation_id", type=UUID)
    email = sub.add_parser(
        "reconcile-email", help="Record a confirmed result from the Resend dashboard"
    )
    email.add_argument("operation_id", type=UUID)
    email.add_argument("result", choices=("received", "confirmed-unsent"))
    args = parser.parse_args()
    config = Settings.from_env()
    if not config.database_url:
        raise SystemExit("Set AGROVISION_DATABASE_URL")
    with sessions_for(config.database_url).begin() as db:
        if args.command == "roster":
            officer = db.scalar(select(User).where(User.clerk_user_id == args.officer))
            if not officer or not officer.active or officer.role != "officer":
                raise SystemExit("Use the Clerk ID of a synced, active officer")
            crop = args.crop.strip().casefold()
            if not 1 <= len(crop) <= 80:
                raise SystemExit("Supply a crop name or *")
            roster_entry(db, officer.id, crop, args.priority)
            print("Officer routing is ready")
        elif args.command == "status":
            for job in db.scalars(
                select(Job).where(Job.incident_id == str(args.incident_id)).order_by(Job.kind)
            ):
                print(
                    job.id, job.kind, job.status, f"attempt={job.attempts}",
                    job.last_error or "", job.provider_message_id or "",
                )
        else:
            job = db.scalar(select(Job).where(Job.id == str(args.operation_id)).with_for_update())
            if args.command == "retry-assignment":
                if not job or job.kind != "assignment" or job.status != "failed":
                    raise SystemExit("Choose an existing failed assignment operation")
            elif args.command == "retry-prediction":
                if (
                    not job
                    or job.kind != "prediction"
                    or job.status != "failed"
                    or (job.last_error != "model_unavailable")
                ):
                    raise SystemExit(
                        "Choose a prediction that failed because the model was unavailable"
                    )
                incident = db.get(Incident, job.incident_id, with_for_update=True)
                prediction = db.get(PredictionRecord, job.incident_id)
                notes = db.scalar(
                    select(Job).where(
                        Job.incident_id == job.incident_id, Job.kind == "coordination"
                    )
                )
                if (
                    incident.state not in {"submitted", "assigned", "under_review"}
                    or prediction.status != "unavailable"
                    or (notes and notes.status not in {"done", "failed"})
                ):
                    raise SystemExit("This report is no longer eligible for prediction recovery")
                prediction.status = "pending"
            else:
                if (
                    not job
                    or job.kind != "assignment_email"
                    or job.status not in {"failed", "uncertain"}
                ):
                    raise SystemExit("Choose an existing failed or uncertain email operation")
                if args.result == "received":
                    job.status, job.last_error = "done", None
                    print("Email receipt recorded")
                    return
                job.external_started_at = None
            job.status, job.available_at, job.attempts, job.last_error = "pending", now(), 0, None
            print("Operation queued with its original ID")


if __name__ == "__main__":
    main()
