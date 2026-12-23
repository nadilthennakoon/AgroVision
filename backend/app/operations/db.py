from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker


def now() -> datetime:
    return datetime.now(UTC)


def identifier() -> str:
    return str(uuid4())


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    __table_args__ = (CheckConstraint("role IN ('farmer', 'officer')", name="known_role"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    password: Mapped[str] = mapped_column(String(255))
    name: Mapped[str] = mapped_column(String(80))
    role: Mapped[str] = mapped_column(String(12))
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class LoginSession(Base):
    __tablename__ = "login_sessions"
    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    csrf: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class OfficerRoster(Base):
    __tablename__ = "officer_roster"
    __table_args__ = (UniqueConstraint("officer_id", "crop", name="one_officer_per_crop"),)
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    officer_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    crop: Mapped[str] = mapped_column(String(80), index=True)
    priority: Mapped[int] = mapped_column(Integer, default=100)


class Incident(Base):
    __tablename__ = "incidents"
    __table_args__ = (
        UniqueConstraint("farmer_id", "submission_key", name="one_farmer_submission"),
        CheckConstraint(
            "state IN ('submitted','assigned','under_review','awaiting_farmer_information',"
            "'resolved','rejected','closed')",
            name="known_incident_state",
        ),
        CheckConstraint("location IS NULL OR consent_at IS NOT NULL", name="location_has_consent"),
        Index("ix_incidents_farmer_created", "farmer_id", "created_at"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    farmer_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    submission_key: Mapped[str] = mapped_column(String(80))
    fingerprint: Mapped[str] = mapped_column(String(64))
    crop: Mapped[str] = mapped_column(String(80))
    symptoms: Mapped[str] = mapped_column(Text)
    location: Mapped[str | None] = mapped_column(String(120))
    consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    state: Mapped[str] = mapped_column(String(35), default="submitted", index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    coordination: Mapped[dict | None] = mapped_column(JSON)
    coordination_status: Mapped[str] = mapped_column(String(12), default="pending")
    sandbox_demo: Mapped[bool] = mapped_column(Boolean, default=False)


class Attachment(Base):
    __tablename__ = "incident_attachments"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    incident_id: Mapped[str] = mapped_column(ForeignKey("incidents.id"), index=True)
    object_key: Mapped[str] = mapped_column(String(36), unique=True)
    size: Mapped[int] = mapped_column(Integer)
    checksum: Mapped[str] = mapped_column(String(64))


class PredictionRecord(Base):
    __tablename__ = "incident_predictions"
    incident_id: Mapped[str] = mapped_column(ForeignKey("incidents.id"), primary_key=True)
    attachment_id: Mapped[str] = mapped_column(ForeignKey("incident_attachments.id"))
    status: Mapped[str] = mapped_column(String(12), default="pending")
    model_version: Mapped[str | None] = mapped_column(String(180))
    result: Mapped[dict | None] = mapped_column(JSON)


class Assignment(Base):
    __tablename__ = "incident_assignments"
    __table_args__ = (
        Index(
            "ix_active_incident_assignment",
            "incident_id",
            unique=True,
            postgresql_where=text("ended_at IS NULL"),
            sqlite_where=text("ended_at IS NULL"),
        ),
        Index("ix_officer_assignments", "officer_id", "ended_at"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    incident_id: Mapped[str] = mapped_column(ForeignKey("incidents.id"))
    officer_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    operation_id: Mapped[str] = mapped_column(String(36), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class InformationRequest(Base):
    __tablename__ = "information_requests"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    incident_id: Mapped[str] = mapped_column(ForeignKey("incidents.id"), index=True)
    officer_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    question: Mapped[str] = mapped_column(Text)
    response: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Verification(Base):
    __tablename__ = "officer_verifications"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    incident_id: Mapped[str] = mapped_column(ForeignKey("incidents.id"), unique=True)
    officer_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    case_version: Mapped[int] = mapped_column(Integer)
    decision: Mapped[str] = mapped_column(String(12))
    guidance: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Event(Base):
    __tablename__ = "incident_history"
    __table_args__ = (Index("ix_incident_history", "incident_id", "id"),)
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    incident_id: Mapped[str] = mapped_column(ForeignKey("incidents.id"))
    actor_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    operation_id: Mapped[str | None] = mapped_column(String(36))
    kind: Mapped[str] = mapped_column(String(35))
    case_version: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (UniqueConstraint("event_id", "recipient_id", name="one_event_notice"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    event_id: Mapped[int] = mapped_column(ForeignKey("incident_history.id"))
    recipient_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    incident_id: Mapped[str] = mapped_column(ForeignKey("incidents.id"))
    kind: Mapped[str] = mapped_column(String(35))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    seen: Mapped[bool] = mapped_column(Boolean, default=False)


class Job(Base):
    __tablename__ = "workflow_jobs"
    __table_args__ = (
        UniqueConstraint("incident_id", "kind", name="one_job_kind_per_incident"),
        Index("ix_ready_jobs", "status", "available_at"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=identifier)
    incident_id: Mapped[str] = mapped_column(ForeignKey("incidents.id"))
    kind: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(12), default="pending")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_token: Mapped[str | None] = mapped_column(String(36))
    last_error: Mapped[str | None] = mapped_column(String(80))
    dedupe_key: Mapped[str | None] = mapped_column(String(80), unique=True)
    external_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


def sessions_for(url: str):
    options = {"pool_pre_ping": True}
    if url.startswith("sqlite"):
        options["connect_args"] = {"check_same_thread": False}
    return sessionmaker(create_engine(url, **options), expire_on_commit=False)
