from dataclasses import dataclass
from os import getenv
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    database_url: str = ""
    attachments: Path = Path("state/attachments")
    clerk_issuer: str = ""
    clerk_authorized_parties: tuple[str, ...] = ()
    clerk_webhook_signing_secret: str = ""
    mode: str = "local"
    choreo_url: str = ""
    choreo_key: str = ""
    choreo_key_header: str = "X-API-Key"
    callback_key: str = ""
    sandbox_email_enabled: bool = False
    langfuse_url: str = ""
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""

    @classmethod
    def from_env(cls):
        mode = getenv("AGROVISION_MODE", "local")
        if mode not in {"local", "live"}:
            raise ValueError("AGROVISION_MODE must be local or live")
        return cls(
            database_url=getenv("AGROVISION_DATABASE_URL", ""),
            attachments=Path(getenv("AGROVISION_ATTACHMENTS", "state/attachments")),
            clerk_issuer=getenv("CLERK_ISSUER", "").strip().rstrip("/"),
            clerk_authorized_parties=tuple(
                origin.strip()
                for origin in getenv("CLERK_AUTHORIZED_PARTIES", "").split(",")
                if origin.strip()
            ),
            clerk_webhook_signing_secret=getenv("CLERK_WEBHOOK_SIGNING_SECRET", ""),
            mode=mode,
            choreo_url=getenv("AGROVISION_CHOREO_URL", ""),
            choreo_key=getenv("AGROVISION_CHOREO_KEY", ""),
            choreo_key_header=getenv("AGROVISION_CHOREO_KEY_HEADER", "X-API-Key"),
            callback_key=getenv("AGROVISION_CALLBACK_KEY", ""),
            sandbox_email_enabled=getenv("AGROVISION_SANDBOX_EMAIL_ENABLED", "").lower() == "true",
            langfuse_url=getenv("AGROVISION_LANGFUSE_URL", ""),
            langfuse_public_key=getenv("AGROVISION_LANGFUSE_PUBLIC_KEY", ""),
            langfuse_secret_key=getenv("AGROVISION_LANGFUSE_SECRET_KEY", ""),
        )
