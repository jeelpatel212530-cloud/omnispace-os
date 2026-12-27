"""
OmniSpace Centralized Typed Configuration (Step 1 & Step 5).

Replaces scattered os.getenv lookups with a single typed Pydantic settings model
parameterized by DEPLOY_MODE (saas | byoc | onprem) and fail-closed startup checks.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, Dict, Literal, Mapping, Optional

from pydantic import BaseModel, ConfigDict, Field

DeployMode = Literal["saas", "byoc", "onprem"]

INSECURE_SECRET_DEFAULTS = {
    "",
    "dev",
    "development",
    "secret",
    "changeme",
    "change-me",
    "test",
    "testing",
    "password",
    "omnispace-dev",
    "omnispace-secret",
    "your-jwt-secret",
    "replace-with-strong-secret",
    "dev-jwt-secret",
    "dev-connector-key",
}

DEFAULT_PINNED_LICENSE_KEY_PATH = (
    Path(__file__).resolve().parent.parent / "deploy" / "keys" / "omnispace_license_pub.pem"
)


class StartupSecurityError(RuntimeError):
    """Raised when fail-closed startup security validation fails."""


def _is_test_runtime(env: Mapping[str, str]) -> bool:
    if env.get("OMNISPACE_FORCE_STRICT_BOOT", "").strip().lower() == "true":
        return False
    if env.get("PYTEST_CURRENT_TEST") or env.get("OMNISPACE_TESTING", "").strip().lower() == "true":
        return True
    if "pytest" in sys.modules or "unittest" in sys.modules:
        return True
    return False


def normalize_deploy_mode(raw: str) -> DeployMode:
    val = (raw or "saas").strip().lower().replace("_", "").replace("-", "")
    if val in ("onprem", "onpremise"):
        return "onprem"
    if val == "byoc":
        return "byoc"
    return "saas"


def _parse_bool(raw: Optional[str], default: bool) -> bool:
    if raw is None or not str(raw).strip():
        return default
    return str(raw).strip().lower() in ("1", "true", "yes", "on")


class OmniSpaceSettings(BaseModel):
    """Centralized validated configuration for OmniSpace across SaaS, BYOC, and On-Prem."""

    model_config = ConfigDict(extra="ignore")

    deploy_mode: DeployMode = "saas"
    dev_mode: bool = False
    port: int = Field(default=8000, ge=1, le=65535)

    # Auth & Security (Fail-Closed Defaults)
    require_auth: bool = True
    jwt_secret: str = ""
    connector_api_key: str = ""
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = ""
    oidc_issuer: str = "https://accounts.google.com"
    admin_emails: str = ""
    master_owner_email: str = ""

    # Licensing (Ed25519)
    license_public_key_path: str = str(DEFAULT_PINNED_LICENSE_KEY_PATH)
    license_public_key_hex: str = ""
    license_token: str = ""
    license_clock_skew_seconds: int = Field(default=300, ge=0, le=3600)
    license_grace_hours: int = Field(default=72, ge=0, le=720)

    # Database & Connection Pool
    database_url: str = ""
    sqlite_path: str = ""
    db_pool_min_size: int = Field(default=2, ge=1, le=50)
    db_pool_max_size: int = Field(default=16, ge=2, le=200)
    db_pool_timeout_seconds: float = Field(default=10.0, ge=0.5, le=120.0)

    # Encryption and backups (read from the environment by backend.tenant_vault and backend.backup)
    data_encryption_secret: str = ""  # wraps every institution's keys; without it JWT_SECRET is used
    backup_key: str = ""  # encrypts backup files; without it no backups are made
    backup_dir: Optional[Path] = None  # where the daily job writes them; without it that job makes none

    # Scheduler
    enable_embedded_scheduler: bool = True
    scheduler_sla_interval_seconds: int = Field(default=60, ge=5, le=3600)
    scheduler_ghost_interval_seconds: int = Field(default=60, ge=15, le=7200)
    scheduler_backup_interval_seconds: int = Field(default=86400, ge=60, le=604800)

    # Local GPU / Spatial-7B Inference Adapter
    local_spatial_llm_url: str = ""
    local_spatial_model_name: str = "omnispace-spatial-7b"
    gpu_request_timeout_seconds: float = Field(default=12.0, ge=1.0, le=120.0)
    gpu_max_concurrency: int = Field(default=4, ge=1, le=64)
    gpu_circuit_failure_threshold: int = Field(default=3, ge=1, le=20)
    gpu_circuit_recovery_seconds: float = Field(default=30.0, ge=1.0, le=600.0)

    # The assistant's language model on this server (read from the environment by backend.local_llm), see docs/local_model.md
    local_llm_url: str = ""  # with /v1 at the end, for example http://ollama:11434/v1
    local_llm_model: str = ""
    local_embed_model: str = ""  # finds documents by their meaning; without it they are found by their words

    # AI Co-Pilot & Voice
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"

    @classmethod
    def from_env(cls, env: Optional[Mapping[str, str]] = None) -> "OmniSpaceSettings":
        src = env if env is not None else os.environ
        raw_mode = src.get("DEPLOY_MODE") or src.get("DEPLOYMENT_MODE") or "saas"
        deploy_mode = normalize_deploy_mode(raw_mode)
        dev_mode = _parse_bool(src.get("OMNISPACE_DEV_MODE"), False)
        is_test = _is_test_runtime(src)

        # REQUIRE_AUTH defaults to True everywhere unless explicitly disabled
        default_require_auth = False if (dev_mode or is_test) else True
        require_auth = _parse_bool(src.get("REQUIRE_AUTH"), default_require_auth)

        # Embedded scheduler defaults to disabled during pytest/unittest
        default_sched = False if is_test else True
        enable_sched = _parse_bool(src.get("ENABLE_EMBEDDED_SCHEDULER"), default_sched)

        return cls(
            deploy_mode=deploy_mode,
            dev_mode=dev_mode,
            port=int(src.get("PORT") or "8000"),
            require_auth=require_auth,
            jwt_secret=(src.get("JWT_SECRET") or "").strip(),
            connector_api_key=(src.get("CONNECTOR_API_KEY") or "").strip(),
            google_client_id=(src.get("GOOGLE_CLIENT_ID") or "").strip(),
            google_client_secret=(src.get("GOOGLE_CLIENT_SECRET") or "").strip(),
            google_redirect_uri=(src.get("GOOGLE_REDIRECT_URI") or "").strip(),
            oidc_issuer=(src.get("OIDC_ISSUER") or "https://accounts.google.com").strip().rstrip("/"),
            admin_emails=(src.get("ADMIN_EMAILS") or "").strip(),
            master_owner_email=(src.get("MASTER_OWNER_EMAIL") or "").strip().lower(),
            license_public_key_path=(
                src.get("OMNISPACE_LICENSE_PUBLIC_KEY_PATH") or str(DEFAULT_PINNED_LICENSE_KEY_PATH)
            ).strip(),
            license_public_key_hex=(src.get("OMNISPACE_LICENSE_PUBLIC_KEY") or "").strip(),
            license_token=(src.get("OMNISPACE_LICENSE_TOKEN") or "").strip(),
            license_clock_skew_seconds=int(src.get("LICENSE_CLOCK_SKEW_SECONDS") or "300"),
            license_grace_hours=int(src.get("LICENSE_GRACE_HOURS") or "72"),
            database_url=(src.get("DATABASE_URL") or "").strip(),
            sqlite_path=(src.get("OMNISPACE_SQLITE_PATH") or "").strip(),
            db_pool_min_size=int(src.get("DB_POOL_MIN_SIZE") or "2"),
            db_pool_max_size=int(src.get("DB_POOL_MAX_SIZE") or "16"),
            db_pool_timeout_seconds=float(src.get("DB_POOL_TIMEOUT_SECONDS") or "10.0"),
            data_encryption_secret=(src.get("DATA_ENCRYPTION_SECRET") or "").strip(),
            backup_key=(src.get("BACKUP_KEY") or "").strip(),
            backup_dir=Path(src["BACKUP_DIR"].strip()) if (src.get("BACKUP_DIR") or "").strip() else None,
            enable_embedded_scheduler=enable_sched,
            scheduler_sla_interval_seconds=int(src.get("SCHEDULER_SLA_INTERVAL_SECONDS") or "60"),
            scheduler_ghost_interval_seconds=int(src.get("SCHEDULER_GHOST_INTERVAL_SECONDS") or "60"),
            scheduler_backup_interval_seconds=int(src.get("SCHEDULER_BACKUP_INTERVAL_SECONDS") or "86400"),
            local_spatial_llm_url=(src.get("LOCAL_SPATIAL_LLM_URL") or "").strip(),
            local_spatial_model_name=(src.get("LOCAL_SPATIAL_MODEL_NAME") or "omnispace-spatial-7b").strip(),
            gpu_request_timeout_seconds=float(src.get("GPU_REQUEST_TIMEOUT_SECONDS") or "12.0"),
            gpu_max_concurrency=int(src.get("GPU_MAX_CONCURRENCY") or "4"),
            gpu_circuit_failure_threshold=int(src.get("GPU_CIRCUIT_FAILURE_THRESHOLD") or "3"),
            gpu_circuit_recovery_seconds=float(src.get("GPU_CIRCUIT_RECOVERY_SECONDS") or "30.0"),
            local_llm_url=(src.get("LOCAL_LLM_URL") or "").strip(),
            local_llm_model=(src.get("LOCAL_LLM_MODEL") or "").strip(),
            local_embed_model=(src.get("LOCAL_EMBED_MODEL") or "").strip(),
            gemini_api_key=(src.get("GEMINI_API_KEY") or "").strip(),
            gemini_model=(src.get("GEMINI_MODEL") or "gemini-3.5-flash-lite").strip(),
        )

    def _is_weak_secret(self, val: str, min_len: int = 32) -> bool:
        cleaned = (val or "").strip()
        if len(cleaned) < min_len:
            return True
        low = cleaned.lower()
        if low in INSECURE_SECRET_DEFAULTS:
            return True
        if any(tok in low for tok in ("changeme", "change_me", "dev-secret", "example", "placeholder")):
            return True
        return False

    def _has_valid_license_public_key(self) -> bool:
        raw = self.license_public_key_hex.strip()
        if raw:
            if raw.lower() in INSECURE_SECRET_DEFAULTS or "changeme" in raw.lower():
                return False
            return len(raw) >= 32
        key_path = Path(self.license_public_key_path)
        if key_path.exists():
            content = key_path.read_text(encoding="utf-8").strip()
            if content and content.lower() not in INSECURE_SECRET_DEFAULTS:
                return len(content) >= 32
        return False

    def validate_startup_security(self, *, strict: Optional[bool] = None) -> Dict[str, Any]:
        """
        Fail-closed startup validator.
        Aborts process boot if JWT_SECRET, CONNECTOR_API_KEY, or the pinned Ed25519
        license public key is missing or set to a development default.
        """
        enforce = strict if strict is not None else (not self.dev_mode and not _is_test_runtime(os.environ))
        failures: list[str] = []

        if self._is_weak_secret(self.jwt_secret, min_len=32):
            failures.append("JWT_SECRET is missing, shorter than 32 chars, or uses a development default.")
        if self._is_weak_secret(self.connector_api_key, min_len=16):
            failures.append("CONNECTOR_API_KEY (X-Connector-Key) is missing, shorter than 16 chars, or uses a development default.")
        for name, value in (("DATA_ENCRYPTION_SECRET", self.data_encryption_secret), ("BACKUP_KEY", self.backup_key)):
            if value and self._is_weak_secret(value, min_len=32):
                failures.append(f"{name} is shorter than 32 chars or uses a development default.")
        if not self._has_valid_license_public_key():
            failures.append("Ed25519 license verification public key is missing or invalid.")
        if not self.require_auth:
            failures.append(f"REQUIRE_AUTH cannot be disabled in deploy_mode='{self.deploy_mode}'.")

        if failures and enforce:
            raise StartupSecurityError(
                "OmniSpace fail-closed startup check aborted boot:\n - " + "\n - ".join(failures)
            )
        return {
            "strict_enforced": enforce,
            "deploy_mode": self.deploy_mode,
            "require_auth": self.require_auth,
            "passed": len(failures) == 0,
            "warnings": failures,
        }


def load_settings(env: Optional[Mapping[str, str]] = None) -> OmniSpaceSettings:
    return OmniSpaceSettings.from_env(env)
