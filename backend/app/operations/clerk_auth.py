from functools import lru_cache
from typing import Annotated
from urllib.parse import urlsplit

import jwt
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import and_, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from standardwebhooks.webhooks import EmptyWebhookSecretError, Webhook, WebhookVerificationError

from .cases import CaseError
from .db import User

ClerkId = Annotated[str, Field(min_length=1, max_length=128)]
USER_EVENTS = {"user.created", "user.updated", "user.deleted"}


@lru_cache(maxsize=4)
def jwks(issuer):
    return jwt.PyJWKClient(f"{issuer}/.well-known/jwks.json", timeout=5)


def session_subject(settings, authorization):
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise CaseError(401, "sign_in_required", "Sign in to continue.")
    issuer = urlsplit(settings.clerk_issuer)
    if (
        issuer.scheme != "https"
        or not issuer.hostname
        or issuer.path
        or issuer.query
        or issuer.fragment
        or issuer.username
        or not settings.clerk_authorized_parties
    ):
        raise CaseError(503, "auth_unavailable", "Clerk sign-in is unavailable.")
    try:
        if jwt.get_unverified_header(token).get("alg") != "RS256":
            raise jwt.InvalidTokenError()
        key = jwks(settings.clerk_issuer).get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token, key.key, algorithms=["RS256"], issuer=settings.clerk_issuer,
            options={"require": ["exp", "iat", "nbf", "iss", "sub", "sid", "azp"]},
        )
        if (
            claims["azp"] not in settings.clerk_authorized_parties
            or claims.get("sts", "active") != "active"
            or not isinstance(claims["sid"], str)
            or not claims["sid"]
            or not 1 <= len(claims["sub"]) <= 128
        ):
            raise jwt.InvalidTokenError()
    except jwt.PyJWKClientConnectionError:
        raise CaseError(503, "auth_unavailable", "Clerk sign-in is temporarily unavailable.") from None
    except jwt.PyJWTError:
        raise CaseError(401, "sign_in_required", "Sign in to continue.") from None
    return claims["sub"]


class EmailVerification(BaseModel):
    status: str | None = None


class ClerkEmail(BaseModel):
    id: ClerkId
    email_address: Annotated[str, Field(min_length=1, max_length=254)]
    verification: EmailVerification | None = None


class ClerkProfile(BaseModel):
    id: ClerkId
    first_name: str | None = None
    last_name: str | None = None
    primary_email_address_id: str | None = None
    email_addresses: list[ClerkEmail] = Field(default_factory=list)
    public_metadata: dict = Field(default_factory=dict)
    updated_at: Annotated[int, Field(strict=True, ge=0)]
    banned: bool = False
    locked: bool = False


class DeletedUser(BaseModel):
    id: ClerkId


def verified_event(secret, payload, headers):
    if not secret:
        raise CaseError(503, "webhook_unavailable", "Clerk user sync is unavailable.")
    try:
        verifier = Webhook(secret)
    except (ValueError, EmptyWebhookSecretError):
        raise CaseError(503, "webhook_unavailable", "Clerk user sync is unavailable.") from None
    # Clerk sends Svix's header names for the Standard Webhooks signature format.
    webhook_headers = {
        f"webhook-{name}": headers.get(f"svix-{name}", "")
        for name in ("id", "timestamp", "signature")
    }
    try:
        event = verifier.verify(payload, webhook_headers)
    except (ValueError, WebhookVerificationError):
        raise CaseError(400, "invalid_webhook", "The Clerk webhook could not be verified.") from None
    if not isinstance(event, dict) or not isinstance(event.get("type"), str):
        raise CaseError(400, "invalid_webhook", "The Clerk webhook payload is invalid.")
    return event


def sync_user(db, event):
    kind = event["type"]
    if kind not in USER_EVENTS:
        return
    deleted = kind == "user.deleted"
    try:
        profile = (DeletedUser if deleted else ClerkProfile).model_validate(event.get("data"))
    except ValidationError:
        raise CaseError(400, "invalid_webhook", "The Clerk user payload is invalid.") from None

    values = {
        "email": None,
        "email_verified": False,
        "name": "Deleted user",
        "role": "farmer",
        "active": False,
        "clerk_deleted": deleted,
    }
    if isinstance(profile, ClerkProfile):
        primary = next(
            (item for item in profile.email_addresses
             if item.id == profile.primary_email_address_id),
            None,
        )
        name = " ".join(part.strip() for part in (profile.first_name, profile.last_name) if part)
        values.update(
            email=primary.email_address if primary else None,
            email_verified=bool(
                primary and primary.verification and primary.verification.status == "verified"
            ),
            name=(name.strip() or "AgroVision user")[:80],
            role="officer" if profile.public_metadata.get("role") == "officer" else "farmer",
            active=not (profile.banned or profile.locked),
            clerk_updated_at=profile.updated_at,
        )

    insert = pg_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
    # Order updates by Clerk's profile revision. A deleted Clerk ID cannot be reactivated.
    where = User.clerk_deleted.is_(False)
    if not deleted:
        where = and_(where, User.clerk_updated_at < values["clerk_updated_at"])
    db.execute(
        insert(User).values(clerk_user_id=profile.id, **values).on_conflict_do_update(
            index_elements=[User.clerk_user_id], set_=values, where=where,
        )
    )
    # A signed replay can supply verification missing from a pre-migration profile.
    # Only update this flag when the stored revision and primary address match.
    if values["email_verified"]:
        db.execute(
            update(User)
            .where(
                User.clerk_user_id == profile.id,
                User.clerk_deleted.is_(False),
                User.clerk_updated_at == profile.updated_at,
                User.email == values["email"],
                User.email_verified.is_(False),
            )
            .values(email_verified=True)
        )
    db.commit()
