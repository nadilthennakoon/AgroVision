import argparse
from getpass import getpass
from os import getenv
from uuid import UUID

from sqlalchemy import select

from .api import EMAIL, PASSWORDS
from .db import Job, OfficerRoster, User, now, sessions_for
from .settings import Settings


def seed_account(db, email, name, role):
    email = email.strip().lower()
    if not EMAIL.fullmatch(email):
        raise SystemExit(f"Supply a valid {role} email")
    user = db.scalar(select(User).where(User.email == email))
    if user:
        if user.role != role or not user.active:
            raise SystemExit(f"The existing {role} account has a different role or is inactive")
        return user
    password = getenv(f"AGROVISION_SEED_{role.upper()}_PASSWORD") or getpass(
        f"New {role} password: "
    )
    if not 12 <= len(password) <= 128:
        raise SystemExit("Passwords must contain 12–128 characters")
    user = User(email=email, name=name, role=role, password=PASSWORDS.hash(password))
    db.add(user)
    db.flush()
    return user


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
    parser = argparse.ArgumentParser(description="Manage the AgroVision demo roster and work queue")
    sub = parser.add_subparsers(dest="command", required=True)
    seed = sub.add_parser("seed", help="Create demo accounts and routing entries")
    seed.add_argument("--farmer", required=True)
    seed.add_argument("--officer", required=True)
    seed.add_argument("--fallback")
    seed.add_argument("--crop", default="tomato")
    status = sub.add_parser("status", help="Inspect the operation IDs and states for one incident")
    status.add_argument("incident_id", type=UUID)
    retry = sub.add_parser("retry-assignment", help="Retry an existing failed assignment operation")
    retry.add_argument("operation_id", type=UUID)
    email = sub.add_parser(
        "reconcile-email", help="Record a confirmed result from the sandbox inbox or provider"
    )
    email.add_argument("operation_id", type=UUID)
    email.add_argument("result", choices=("received", "confirmed-unsent"))
    args = parser.parse_args()
    config = Settings.from_env()
    if not config.database_url:
        raise SystemExit("Set AGROVISION_DATABASE_URL")
    with sessions_for(config.database_url).begin() as db:
        if args.command == "seed":
            seed_account(db, args.farmer, "Demo Farmer", "farmer")
            officer = seed_account(db, args.officer, "Demo Officer", "officer")
            crop = args.crop.strip().casefold()
            if not 1 <= len(crop) <= 80 or crop == "*":
                raise SystemExit("Supply a crop name for primary routing")
            roster_entry(db, officer.id, crop, 10)
            fallback = (
                seed_account(db, args.fallback, "Backup Officer", "officer")
                if args.fallback
                else officer
            )
            roster_entry(db, fallback.id, "*", 100)
            print("Demo accounts and routing entries are ready")
        elif args.command == "status":
            for job in db.scalars(
                select(Job).where(Job.incident_id == str(args.incident_id)).order_by(Job.kind)
            ):
                print(job.id, job.kind, job.status, f"attempt={job.attempts}", job.last_error or "")
        else:
            job = db.scalar(select(Job).where(Job.id == str(args.operation_id)).with_for_update())
            if args.command == "retry-assignment":
                if not job or job.kind != "assignment" or job.status != "failed":
                    raise SystemExit("Choose an existing failed assignment operation")
            else:
                if (
                    not job
                    or job.kind != "sandbox_email"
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
