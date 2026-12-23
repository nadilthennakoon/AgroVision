from dataclasses import dataclass
from os import getenv
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    database_url: str = ""
    attachments: Path = Path("state/attachments")
    secure_cookies: bool = True
    invite_code: str = ""
    mode: str = "local"
    choreo_url: str = ""
    choreo_key: str = ""
    choreo_key_header: str = "X-API-Key"
    callback_key: str = ""
    sandbox_farmer: str = ""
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
            secure_cookies=mode == "live"
            or getenv("AGROVISION_SECURE_COOKIES", "true").lower() != "false",
            invite_code=getenv("AGROVISION_INVITE_CODE", ""),
            mode=mode,
            choreo_url=getenv("AGROVISION_CHOREO_URL", ""),
            choreo_key=getenv("AGROVISION_CHOREO_KEY", ""),
            choreo_key_header=getenv("AGROVISION_CHOREO_KEY_HEADER", "X-API-Key"),
            callback_key=getenv("AGROVISION_CALLBACK_KEY", ""),
            sandbox_farmer=getenv("AGROVISION_SANDBOX_FARMER", "").strip().lower(),
            langfuse_url=getenv("AGROVISION_LANGFUSE_URL", ""),
            langfuse_public_key=getenv("AGROVISION_LANGFUSE_PUBLIC_KEY", ""),
            langfuse_secret_key=getenv("AGROVISION_LANGFUSE_SECRET_KEY", ""),
        )
