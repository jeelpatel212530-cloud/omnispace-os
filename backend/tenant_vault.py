"""
Encryption of what an institution keeps private, and the rule that the platform's own people cannot open it.

- Each institution has its own random keys. They encrypt its documents, tasks, profile, cloud passwords
  and personal storage (AES-256-GCM).
- Those keys are stored in the database only in wrapped form. Unwrapping needs a secret that is NOT in
  the database: DATA_ENCRYPTION_SECRET from the server's environment, or JWT_SECRET if that is not set.
  A copy of the database alone is therefore unreadable. Whoever holds the server and its environment can
  read it; keys held by the institution itself (AWS, Azure, Google, HashiCorp) are not available yet.
- After changing the secret, run scripts/reencrypt.py.
- MASTER_OWNER, MASTER_ADMIN, PLATFORM_ADMIN and ON_PREM_ADMIN are refused here. An institution's admin
  can open its data to the platform team for a limited time: see backend.platform_access. This engine
  only ever sees the institution's own roles.
"""

from __future__ import annotations

import base64
import contextlib
import copy
import hashlib
import hmac
import json
import os
import secrets
import uuid
from typing import Any, Callable, Dict, List, Optional, Tuple

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from backend.core import PermissionDeniedError, TenantIsolationError, iso_now

SERVICE_PROVIDER_BLOCKED_ROLES = {
    "MASTER_OWNER",
    "MASTER_ADMIN",
    "PLATFORM_ADMIN",
    "ON_PREM_ADMIN",
}

# What the vault record says about where its key comes from. Old records name other providers, which
# were never really connected; they are moved to this one.
SERVER_KEY = "OMNISPACE_SERVER_KEY"

SENSITIVE_KEY_TOKENS = (
    "secret",
    "password",
    "passphrase",
    "token",
    "api_key",
    "access_key",
    "private_key",
    "kek",
    "dek",
    "dsn",
    "connection_string",
    "sas_token",
    "service_account_json",
    "authorization",
    "ciphertext",
)


def redact_sensitive_payload(obj: Any) -> Any:
    """Recursively scrub secrets, keys, DSNs, and tokens from logs & audit trails."""
    if isinstance(obj, dict):
        cleaned: Dict[str, Any] = {}
        for k, v in obj.items():
            kl = str(k).lower()
            if any(tok in kl for tok in SENSITIVE_KEY_TOKENS):
                cleaned[k] = "[REDACTED]"
            else:
                cleaned[k] = redact_sensitive_payload(v)
        return cleaned
    if isinstance(obj, list):
        return [redact_sensitive_payload(item) for item in obj]
    if isinstance(obj, str):
        low = obj.lower()
        if low.startswith(("postgres://", "postgresql://", "mysql://", "mongodb://")):
            return "[REDACTED_DSN]"
        if "-----begin " in low and "private key" in low:
            return "[REDACTED_PRIVATE_KEY]"
    return obj


def derive_key(secret: str, salt: bytes, purpose: str) -> bytes:
    """A 256-bit key for one purpose. The secret must be long and random (backend.config checks that)."""
    return HKDF(algorithm=SHA256(), length=32, salt=salt, info=f"omnispace:{purpose}".encode()).derive(secret.encode())


# Which settings for messages are secrets (backend/stage6_hardening.py)
MESSAGE_SECRETS = (("webhook", "signing_secret"), ("email", "smtp_password"), ("whatsapp", "bearer_token"))
# Whoever knows the address of a Slack, Teams or Discord webhook can write there: the address itself is the key
MESSAGE_ADDRESSES = (("webhook", "url"), ("whatsapp", "api_url"))
MESSAGE_SEALED = (*MESSAGE_SECRETS, *MESSAGE_ADDRESSES)


def server_secret() -> str:
    # The last one is only reached in local development: elsewhere the app does not start without JWT_SECRET.
    return os.getenv("DATA_ENCRYPTION_SECRET", "").strip() or os.getenv("JWT_SECRET", "").strip() or "local development only"


def aead_encrypt(key: bytes, plaintext: bytes, aad: bytes = b"") -> Dict[str, str]:
    nonce = secrets.token_bytes(12)
    return {
        "alg": "AES-256-GCM",
        "nonce": base64.b64encode(nonce).decode("ascii"),
        "ciphertext": base64.b64encode(AESGCM(key).encrypt(nonce, plaintext, aad)).decode("ascii"),
    }


def aead_decrypt(key: bytes, envelope: Dict[str, str], aad: bytes = b"") -> bytes:
    """Decrypt, or raise InvalidTag if the key is wrong or anything was changed."""
    nonce, ciphertext = base64.b64decode(envelope["nonce"]), base64.b64decode(envelope["ciphertext"])
    if envelope["alg"] == "AES-256-GCM":
        return AESGCM(key).decrypt(nonce, ciphertext, aad)
    return _decrypt_without_aes(key, nonce, ciphertext, base64.b64decode(envelope["tag"]), aad)


def _decrypt_without_aes(key: bytes, nonce: bytes, ciphertext: bytes, tag: bytes, aad: bytes) -> bytes:
    """Data written until December 2026 on servers without the `cryptography` package (AEAD-HMAC-SHA256-CTR)."""
    def expand(info: bytes) -> bytes:
        return hmac.new(key, info + b"\x01", hashlib.sha256).digest()

    if not hmac.compare_digest(hmac.new(expand(b"omnispace-aead-mac-v1"), aad + nonce + ciphertext, hashlib.sha256).digest(), tag):
        raise InvalidTag
    stream = b"".join(
        hmac.new(expand(b"omnispace-aead-enc-v1"), nonce + block.to_bytes(4, "big"), hashlib.sha256).digest()
        for block in range(len(ciphertext) // 32 + 1)
    )
    return bytes(a ^ b for a, b in zip(ciphertext, stream, strict=False))


class ProtectedDataLockedError(ValueError):
    """An institution's keys cannot be unwrapped with what this server knows."""


class TenantVaultEngine:
    """Keeps each institution's keys, encrypts and decrypts with them, and refuses the platform's own people."""

    def __init__(
        self, store: Any, make_backup: Optional[Callable[[str], Dict[str, Any]]] = None,
        make_move_file: Optional[Callable[[str], Tuple[Dict[str, Any], str]]] = None,
    ) -> None:
        self.store = store
        self.make_backup = make_backup  # both from backend.backup, for one institution; set in backend.deps
        self.make_move_file = make_move_file
        for tenant_id in list(store.organizations):
            with contextlib.suppress(ProtectedDataLockedError):  # reported by problems()
                self.ensure_tenant_vault(tenant_id)

    # -- keys ----------------------------------------------------------
    def ensure_tenant_vault(self, tenant_id: str) -> Dict[str, Any]:
        self.store._assert_tenant(tenant_id)
        vault = self.store.tenant_vaults.get(tenant_id)
        if vault is None:
            vault = self._new_vault(tenant_id, version=1)
        elif "keys" not in vault:
            vault = self.move_old_vault(tenant_id)
        return vault

    @classmethod
    def new_vault(cls, tenant_id: str, version: int = 1) -> Dict[str, Any]:
        vault: Dict[str, Any] = {
            "tenant_id": tenant_id, "kms_provider": SERVER_KEY, "kms_key_uri": "Kept by the server, outside the database",
            "salt": secrets.token_hex(16), "key_version": 0, "keys": {}, "created_at": iso_now(), "rotated_at": iso_now(),
        }
        cls._add_key(vault, version)
        return vault

    def _new_vault(self, tenant_id: str, version: int) -> Dict[str, Any]:
        vault = self.store.tenant_vaults[tenant_id] = self.new_vault(tenant_id, version)
        return vault

    @staticmethod
    def _wrapping_key(vault: Dict[str, Any], secret: str) -> bytes:
        return derive_key(secret, bytes.fromhex(vault["salt"]), f"institution:{vault['tenant_id']}")

    @classmethod
    def _add_key(cls, vault: Dict[str, Any], version: int) -> None:
        """New data is encrypted with the newest key. Earlier ones stay, to read what they encrypted."""
        vault["keys"][str(version)] = cls._wrap(vault, server_secret(), version, secrets.token_bytes(32))
        vault["key_version"], vault["rotated_at"] = version, iso_now()

    @classmethod
    def _wrap(cls, vault: Dict[str, Any], secret: str, version: Any, key: bytes) -> Dict[str, str]:
        return aead_encrypt(cls._wrapping_key(vault, secret), key, aad=f"wrap:{vault['tenant_id']}:v{version}".encode())

    @classmethod
    def _unwrap(cls, vault: Dict[str, Any], secret: str, version: Any) -> bytes:
        aad = f"wrap:{vault['tenant_id']}:v{version}".encode()
        try:
            return aead_decrypt(cls._wrapping_key(vault, secret), vault["keys"][str(version)], aad=aad)
        except InvalidTag:
            raise ProtectedDataLockedError(
                "This institution's protected data cannot be opened, because the server's encryption secret was "
                "changed. Whoever runs the server can fix this with scripts/reencrypt.py."
            ) from None

    def change_secret(self, tenant_id: str, old_secret: str) -> bool:
        """Wrap the institution's keys with the server's present secret. False if they already are."""
        vault = self.ensure_tenant_vault(tenant_id)
        try:
            self._unwrap(vault, server_secret(), vault["key_version"])
            return False
        except ProtectedDataLockedError:
            vault["keys"] = self.rewrapped(vault, old_secret, server_secret())["keys"]
        return True

    @classmethod
    def rewrapped(cls, vault: Dict[str, Any], old_secret: str, new_secret: str) -> Dict[str, Any]:
        """The same vault with its keys under another secret, for example to move to another server."""
        keys = {version: cls._unwrap(vault, old_secret, version) for version in vault["keys"]}
        return {**vault, "keys": {version: cls._wrap(vault, new_secret, version, key) for version, key in keys.items()}}

    def problems(self) -> List[str]:
        """What the operator should fix. Shown on the public readiness page, so it names nobody."""
        locked = 0
        for tenant_id in self.store.organizations:
            vault = self.store.tenant_vaults.get(tenant_id)
            try:
                if vault and "keys" in vault:
                    self._unwrap(vault, server_secret(), vault["key_version"])
                elif vault:
                    locked += 1
            except ProtectedDataLockedError:
                locked += 1
        return [f"The protected data of {locked} institution(s) cannot be opened. See README, Encryption."] if locked else []

    # -- data from before December 2026 --------------------------------
    def move_old_vault(self, tenant_id: str, passphrase: Optional[str] = None) -> Dict[str, Any]:
        """
        Until December 2026 the wrapping key was made from values in the same database, so it protected
        nothing. Encrypt everything again with a new key. A passphrase was never kept anywhere, so data
        locked with one can only be moved by someone who still knows it.
        """
        old = self.store.tenant_vaults[tenant_id]
        material = passphrase or f"tenant-cmek::{tenant_id}::{old['kms_key_uri']}"
        wrapping_key = hashlib.pbkdf2_hmac("sha256", material.encode(), bytes.fromhex(old["salt_hex"]), 60000, dklen=32)
        try:
            key = aead_decrypt(wrapping_key, old["wrapped_dek"], aad=f"wrap:{tenant_id}:v{old['key_version']}".encode())
        except InvalidTag:
            raise ProtectedDataLockedError(
                "This institution's protected data was locked with a passphrase that the app never kept. Whoever "
                "runs the server can open it again with scripts/reencrypt.py and that passphrase."
            ) from None
        opened = [(holder, place, self._decrypt(key, record), record) for holder, place, record in self._encrypted_records(tenant_id)]
        vault = self._new_vault(tenant_id, version=int(old["key_version"]) + 1)
        for holder, place, content, record in opened:
            holder[place] = {**self.encrypt_tenant_json(tenant_id, content, record["context_label"]), "encrypted_at": record["encrypted_at"]}
        return vault

    def _encrypted_records(self, tenant_id: str) -> List[Tuple[Any, Any, Dict[str, Any]]]:
        """Everything of this institution that is stored encrypted: what holds it, under which key or index, and the record."""
        store = self.store
        places: List[Tuple[Any, Any]] = [(store.org_workspaces_data, tenant_id), (store.org_profiles, tenant_id)]
        places += [(connection, "encrypted_credentials") for connection in store.storage_connections.get(tenant_id, [])]
        places += [(connection, "backup_key") for connection in store.storage_connections.get(tenant_id, [])]
        places += [(source, "secret") for source in store.data_sources.values() if source["tenant_id"] == tenant_id]
        places += [(group, "students") for group in store.student_groups.values() if group["tenant_id"] == tenant_id]
        places += [(plan, "seats") for plan in store.exam_plans.values() if plan["tenant_id"] == tenant_id]
        places += [(store.exam_needs[tenant_id], "students")] if tenant_id in store.exam_needs else []
        places += [(document, "content") for document in store.knowledge_documents.values() if document["tenant_id"] == tenant_id]
        messages, voice = store.notification_configs.get(tenant_id), store.voice_configs.get(tenant_id)
        places += [(messages[channel], field) for channel, field in MESSAGE_SEALED] if messages else []
        places += [(voice, "api_bearer_token")] if voice else []
        for owner, items in store.personal_vaults.items():
            if owner.startswith(f"{tenant_id}::"):
                places += [(items, index) for index in range(len(items))]
        found = [(holder, place, holder.get(place) if isinstance(holder, dict) else holder[place]) for holder, place in places]
        return [(holder, place, record) for holder, place, record in found if isinstance(record, dict) and record.get("encrypted")]

    # -- a password or key among the settings --------------------------
    def seal(self, tenant_id: str, secret: Any) -> Any:
        """A secret as it is saved. Nothing stays nothing, and what is sealed already stays as it is."""
        return self.encrypt_tenant_json(tenant_id, secret, "setting") if secret and isinstance(secret, str) else secret

    def unseal(self, tenant_id: str, saved: Any) -> str:
        """The secret itself. Settings from before December 2026 hold it as it is, until seal_old_settings()."""
        return str(self.decrypt_tenant_json(tenant_id, saved) if isinstance(saved, dict) else saved or "")

    def seal_old_settings(self) -> None:
        for tenant_id in list(self.store.organizations):
            messages, voice = self.store.notification_configs.get(tenant_id), self.store.voice_configs.get(tenant_id)
            places = [(messages.get(channel, {}), field) for channel, field in MESSAGE_SEALED] if messages else []
            for holder, field in [*places, *([(voice, "api_bearer_token")] if voice else [])]:
                if holder.get(field) and isinstance(holder[field], str):
                    with contextlib.suppress(ProtectedDataLockedError):  # problems() already asks the operator to unlock it
                        holder[field] = self.seal(tenant_id, holder[field])

    # -- encrypting and decrypting -------------------------------------
    def encrypt_tenant_json(self, tenant_id: str, payload: Any, context_label: str = "content") -> Dict[str, Any]:
        vault = self.ensure_tenant_vault(tenant_id)
        version = vault["key_version"]
        raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()
        return {
            "encrypted": True,
            "tenant_id": tenant_id,
            "key_version": version,
            "context_label": context_label,
            "envelope": aead_encrypt(
                self._unwrap(vault, server_secret(), version), raw, aad=f"{tenant_id}:{context_label}:v{version}".encode()
            ),
            "encrypted_at": iso_now(),
        }

    def decrypt_tenant_json(self, tenant_id: str, encrypted_record: Dict[str, Any]) -> Any:
        if not encrypted_record.get("encrypted"):
            return encrypted_record
        if encrypted_record.get("tenant_id") != tenant_id:
            raise TenantIsolationError("Cross-tenant ciphertext decryption blocked.")
        vault = self.ensure_tenant_vault(tenant_id)
        return self._decrypt(self._unwrap(vault, server_secret(), encrypted_record["key_version"]), encrypted_record)

    @staticmethod
    def _decrypt(key: bytes, record: Dict[str, Any]) -> Any:
        aad = f"{record['tenant_id']}:{record['context_label']}:v{record['key_version']}".encode()
        return json.loads(aead_decrypt(key, record["envelope"], aad=aad))

    # ------------------------------------------------------------------
    # Immutable Redacted Audit Logging
    # ------------------------------------------------------------------
    def _record_audit(
        self,
        tenant_id: str,
        actor_role: str,
        actor_id: str,
        action: str,
        outcome: str,
        details: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        entry = {
            "audit_id": f"sec-{uuid.uuid4().hex[:10]}",
            "timestamp": iso_now(),
            "tenant_id": tenant_id,
            "actor_role": actor_role,
            "actor_id": actor_id or actor_role,
            "action": action,
            "outcome": outcome,
            "details": redact_sensitive_payload(details or {}),
        }
        self.store.security_audit_log.insert(0, entry)
        return entry

    # ------------------------------------------------------------------
    # Strict Backend Authorization & Zero-Visibility Firewall
    # ------------------------------------------------------------------
    def assert_tenant_content_access(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
        action: str = "read_tenant_content",
        required_scope: str = "workspace_read",
        actor_id: str = "",
        require_org_admin: bool = False,
    ) -> Dict[str, Any]:
        """
        Strict backend authorization gate called on EVERY tenant content request:
        1. Blocks MASTER_OWNER / MASTER_ADMIN / PLATFORM_ADMIN / ON_PREM_ADMIN. When an
           institution opens its data to the platform team, backend.deps.platform_gate()
           passes the request on with the institution admin's role.
        2. Blocks cross-tenant access (actor_tenant_id != target_tenant_id).
        3. Optionally requires CENTRAL_ADMIN (Org Admin) for sensitive config mutations.
        """
        self.store._assert_tenant(target_tenant_id)
        norm_role = (actor_role or "STANDARD_USER").upper()

        # 1. Service-provider / Master-owner zero-visibility firewall
        if norm_role in SERVICE_PROVIDER_BLOCKED_ROLES:
            self._record_audit(
                target_tenant_id,
                norm_role,
                actor_id or norm_role,
                action,
                "DENIED_ZERO_VISIBILITY_FIREWALL",
                {"reason": "Master Owner / Master Admin has zero default access to tenant content."},
            )
            raise PermissionDeniedError(
                f"Zero-Visibility Firewall: '{norm_role}' cannot access tenant '{target_tenant_id}' "
                "content. The institution's admin can allow it under People and permissions > Access for the platform team."
            )

        # 2. Cross-tenant isolation check
        if actor_tenant_id != target_tenant_id:
            self._record_audit(
                target_tenant_id,
                norm_role,
                actor_id or actor_tenant_id,
                action,
                "DENIED_CROSS_TENANT",
                {"actor_tenant_id": actor_tenant_id, "target_tenant_id": target_tenant_id},
            )
            raise PermissionDeniedError(
                f"Tenant Isolation Violation: actor from '{actor_tenant_id}' cannot access '{target_tenant_id}'."
            )

        # 3. Org-Admin gate for administrative mutations
        if require_org_admin and norm_role != "CENTRAL_ADMIN":
            self._record_audit(
                target_tenant_id,
                norm_role,
                actor_id or norm_role,
                action,
                "DENIED_INSUFFICIENT_ORG_ROLE",
                {"required_role": "CENTRAL_ADMIN"},
            )
            raise PermissionDeniedError(
                f"Organisation Admin (CENTRAL_ADMIN) privileges required for '{action}'."
            )

        return {"authorized": True, "access_mode": "TENANT_MEMBER"}

    # ------------------------------------------------------------------
    # What an institution's admin can see and do
    # ------------------------------------------------------------------
    def get_vault_status(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
    ) -> Dict[str, Any]:
        self.assert_tenant_content_access(
            actor_role, actor_tenant_id, target_tenant_id, action="view_vault_status", required_scope="vault_read"
        )
        vault = self.ensure_tenant_vault(target_tenant_id)
        audit = [
            copy.deepcopy(a)
            for a in self.store.security_audit_log
            if a["tenant_id"] == target_tenant_id
        ][:40]
        return {
            "tenant_id": target_tenant_id,
            "kms_provider": vault["kms_provider"],
            "kms_key_uri": vault["kms_key_uri"],
            "key_version": vault["key_version"],
            "encryption_algorithm": "AES-256-GCM",
            "cmek_customer_managed": False,
            "master_admin_access_default": "BLOCKED",
            "rotated_at": vault["rotated_at"],
            "supported_kms_providers": [SERVER_KEY],
            "security_audit_log": audit,
        }

    def configure_cmek(self, actor_role: str, actor_tenant_id: str, target_tenant_id: str, kms_provider: str, kms_key_uri: str) -> Dict[str, Any]:
        """Keys held by the institution's own key service. No service is connected, so this never pretends one is."""
        self.assert_tenant_content_access(
            actor_role, actor_tenant_id, target_tenant_id,
            action="configure_cmek", required_scope="vault_admin", require_org_admin=True,
        )
        raise ValueError(
            "Not available yet: OmniSpace cannot use a key from AWS, Azure, Google or HashiCorp. Your data stays "
            "encrypted with your institution's own key, which this server protects."
        )

    def rotate_tenant_key(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
    ) -> Dict[str, Any]:
        self.assert_tenant_content_access(
            actor_role, actor_tenant_id, target_tenant_id,
            action="rotate_tenant_key", required_scope="vault_admin", require_org_admin=True,
        )
        vault = self.ensure_tenant_vault(target_tenant_id)
        self._unwrap(vault, server_secret(), vault["key_version"])  # never add a key while the old ones cannot be read
        self._add_key(vault, int(vault["key_version"]) + 1)
        self._record_audit(
            target_tenant_id, actor_role, actor_tenant_id, "KEY_ROTATED", "SUCCESS", {"key_version": vault["key_version"]},
        )
        return self.get_vault_status(actor_role, actor_tenant_id, target_tenant_id)

    def export_move_file(self, actor_role: str, tenant_id: str) -> Tuple[Dict[str, Any], str]:
        """Everything of the institution in a file for its own server, and the key that opens it."""
        self.assert_tenant_content_access(
            actor_role, tenant_id, tenant_id, action="export_move_file", required_scope="vault_backup", require_org_admin=True,
        )
        document, move_key = self.make_move_file(tenant_id)
        self._record_audit(tenant_id, actor_role, tenant_id, "MOVE_FILE_EXPORTED", "SUCCESS", {"sha256": document["sha256"][:16]})
        return document, move_key

    def export_encrypted_backup(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
    ) -> Dict[str, Any]:
        """The institution's whole data as one encrypted file, which scripts/restore.py can put back."""
        self.assert_tenant_content_access(
            actor_role, actor_tenant_id, target_tenant_id,
            action="export_encrypted_backup", required_scope="vault_backup", require_org_admin=True,
        )
        document = self.make_backup(target_tenant_id)
        self._record_audit(
            target_tenant_id, actor_role, actor_tenant_id, "ENCRYPTED_BACKUP_EXPORTED", "SUCCESS", {"sha256": document["sha256"][:16]},
        )
        return document
