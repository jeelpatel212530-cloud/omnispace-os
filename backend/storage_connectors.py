"""
OmniSpace Multi-Organization Provisioning, Tenant-Specific Cloud/On-Premise
Storage Connectors (AWS, Azure, Google Cloud, S3-Compatible, On-Premise),
and Encrypted Personal Data Vaults.
"""

from __future__ import annotations

import copy
import hashlib
import ipaddress
import re
import urllib.parse
import uuid
from typing import Any, Dict, List, Optional

from backend.aws_probe import (
    HttpTransport,
    _default_http_transport,
    extract_aws_credentials,
    validate_aws_region,
    validate_s3_bucket_name,
    verify_aws_connection,
)
from backend.core import PermissionDeniedError, TenantIsolationError, iso_now
from backend.tenant_vault import TenantVaultEngine


SUPPORTED_CLOUD_PROVIDERS = {
    "AWS": {
        "label": "Amazon Web Services (AWS)",
        "object_storage": "Amazon S3",
        "database": "Amazon RDS / Aurora PostgreSQL",
        "kms": "AWS KMS",
        "required_fields": ["bucket_or_container", "region"],
        "auth_modes": ["IAM_ROLE_STS", "SCOPED_ACCESS_KEYS"],
    },
    "AZURE": {
        "label": "Microsoft Azure",
        "object_storage": "Azure Blob Storage",
        "database": "Azure Database for PostgreSQL",
        "kms": "Azure Key Vault",
        "required_fields": ["storage_account", "bucket_or_container"],
        "auth_modes": ["MANAGED_IDENTITY", "SERVICE_PRINCIPAL", "SCOPED_SAS_TOKEN"],
    },
    "GCP": {
        "label": "Google Cloud Platform (GCP)",
        "object_storage": "Google Cloud Storage (GCS)",
        "database": "Cloud SQL for PostgreSQL / AlloyDB",
        "kms": "Google Cloud KMS",
        "required_fields": ["project_id", "bucket_or_container"],
        "auth_modes": ["WORKLOAD_IDENTITY_FEDERATION", "SCOPED_SERVICE_ACCOUNT"],
    },
    "S3_COMPATIBLE": {
        "label": "S3-Compatible Cloud (Cloudflare R2 / Backblaze B2 / Wasabi)",
        "object_storage": "S3-Compatible Bucket",
        "database": "External PostgreSQL (Optional)",
        "kms": "Tenant-Managed CMEK / HashiCorp Vault",
        "required_fields": ["endpoint_url", "bucket_or_container"],
        "auth_modes": ["SCOPED_ACCESS_KEYS"],
    },
    "ON_PREMISE": {
        "label": "On-Premise Storage & Database (MinIO / NAS / Self-Hosted Postgres)",
        "object_storage": "On-Prem MinIO / S3 / Local NAS Gateway",
        "database": "On-Prem PostgreSQL / Isolated SQLite",
        "kms": "HashiCorp Vault / Local HSM / Tenant-Managed Key",
        "required_fields": ["endpoint_url", "bucket_or_container"],
        "auth_modes": ["LOCAL_AGENT_MTLS", "SCOPED_ACCESS_KEYS"],
    },
    "OMNISPACE_MANAGED_ISOLATED": {
        "label": "OmniSpace Isolated Tenant Storage (Default)",
        "object_storage": "Per-Tenant Encrypted Namespace",
        "database": "Neon PostgreSQL RLS / Per-Tenant SQLite",
        "kms": "Tenant-Controlled CMEK",
        "required_fields": [],
        "auth_modes": ["TENANT_ISOLATED_DEFAULT"],
    },
}

METADATA_BLOCKED_HOSTS = {
    "169.254.169.254",
    "fd00:ec2::254",
    "metadata.google.internal",
    "metadata.goog",
    "100.100.100.200",
}


def _validate_endpoint_ssrf(endpoint_url: str, allow_private_lan: bool = False) -> None:
    if not endpoint_url:
        return
    parsed = urllib.parse.urlparse(endpoint_url)
    if parsed.scheme not in ("https", "http"):
        raise ValueError("Storage endpoint URL must use http:// or https://.")
    host = (parsed.hostname or "").strip().lower()
    if not host or host in METADATA_BLOCKED_HOSTS:
        raise ValueError("Blocked cloud metadata endpoint (SSRF protection).")
    if not allow_private_lan:
        try:
            ip = ipaddress.ip_address(host)
            if ip.is_private or ip.is_loopback or ip.is_link_local:
                raise ValueError(
                    "Private/loopback IPs are only allowed for ON_PREMISE connections."
                )
        except ValueError as exc:
            if "Private/loopback" in str(exc):
                raise
            if host in ("localhost", "127.0.0.1", "::1"):
                raise ValueError("Localhost endpoints require ON_PREMISE storage mode.")


def _slugify_tenant_id(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    if len(slug) < 3:
        slug = f"org-{uuid.uuid4().hex[:6]}"
    return slug[:40]


class StorageAndOrgProvisioningEngine:
    """
    Handles:
    1. Concurrent multi-organization provisioning & lifecycle.
    2. Tenant-specific cloud (AWS / Azure / GCP / S3-Compatible) & on-premise
       storage + dedicated database connection registry (credentials encrypted under tenant CMEK).
    3. Per-member encrypted Personal Data Vaults scoped to (tenant_id, owner_email).
    """

    def __init__(
        self,
        store: Any,
        vault: TenantVaultEngine,
        persistence: Any = None,
        http_transport: Optional[HttpTransport] = None,
    ) -> None:
        self.store = store
        self.vault = vault
        self.persistence = persistence
        self.http_transport: HttpTransport = http_transport or _default_http_transport
        self._ensure_initialized()

    def _ensure_initialized(self) -> None:
        if not hasattr(self.store, "storage_connections") or not isinstance(self.store.storage_connections, dict):
            self.store.storage_connections = {}
        if not hasattr(self.store, "personal_vaults") or not isinstance(self.store.personal_vaults, dict):
            self.store.personal_vaults = {}
        for tid in list(self.store.organizations.keys()):
            if tid not in self.store.storage_connections:
                self._seed_default_connection(tid)

    def _seed_default_connection(self, tenant_id: str) -> None:
        org = self.store.organizations.get(tenant_id, {})
        tier = org.get("deployment_tier", "SAAS").upper()
        default_provider = "AWS" if tier == "BYOC" else ("ON_PREMISE" if tier == "ON_PREM" else "OMNISPACE_MANAGED_ISOLATED")
        conn_id = f"conn-{tenant_id}-primary"
        self.store.storage_connections[tenant_id] = [
            {
                "connection_id": conn_id,
                "tenant_id": tenant_id,
                "name": f"{org.get('name', tenant_id)} Primary Storage",
                "provider": default_provider,
                "storage_scope": "ORG_CLOUD" if default_provider in ("AWS", "AZURE", "GCP", "S3_COMPATIBLE") else ("ON_PREMISE" if default_provider == "ON_PREMISE" else "ISOLATED_DEFAULT"),
                "bucket_or_container": f"omnispace-{tenant_id}-vault",
                "region": "ap-south-1" if default_provider == "AWS" else "asia-south1",
                "endpoint_url": "",
                "storage_account": "",
                "project_id": "",
                "auth_mode": SUPPORTED_CLOUD_PROVIDERS[default_provider]["auth_modes"][0],
                "dedicated_db_configured": False,
                "encrypted_credentials": None,
                "credential_type": "NONE",
                "status": "ACTIVE" if default_provider == "OMNISPACE_MANAGED_ISOLATED" else "UNVERIFIED",
                "is_primary": True,
                "created_at": iso_now(),
                "last_tested_at": iso_now() if default_provider == "OMNISPACE_MANAGED_ISOLATED" else None,
            }
        ]

    # ------------------------------------------------------------------
    # Multi-Organization Concurrent Provisioning
    # ------------------------------------------------------------------
    def provision_organization(
        self,
        name: str,
        deployment_tier: str = "BYOC",
        preferred_cloud: str = "AWS",
        tenant_id: Optional[str] = None,
        campus_name: Optional[str] = None,
        admin_email: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Provision a brand-new, fully isolated organization concurrently alongside existing orgs."""
        self._ensure_initialized()
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Organization name is required.")
        tid = _slugify_tenant_id(tenant_id or clean_name)
        if tid in self.store.organizations:
            tid = f"{tid}-{uuid.uuid4().hex[:4]}"

        tier = deployment_tier.strip().upper()
        if tier not in ("SAAS", "BYOC", "ON_PREM"):
            tier = "BYOC"
        provider = preferred_cloud.strip().upper()
        if provider not in SUPPORTED_CLOUD_PROVIDERS:
            provider = "OMNISPACE_MANAGED_ISOLATED"

        org = {
            "tenant_id": tid,
            "name": clean_name,
            "deployment_tier": tier,
            "license_key_hash": hashlib.sha256(f"OMNISPACE-{tid}-{iso_now()}".encode("utf-8")).hexdigest(),
            "wifi_polling_enabled": False,
            "ai_copilot_mode": "LOCAL_BUILT_IN",
            "bms_mode": "RECOMMEND_ONLY",
            "bms_validated_by": None,
            "bms_pilot_ref": None,
            "preferred_cloud": provider,
            "created_at": iso_now(),
            "isolation_mode": "DEDICATED_TENANT_NAMESPACE",
        }
        self.store.organizations[tid] = org

        # Create starter campus, building, floor, zone, and one initial space
        camp_id = f"camp-{tid[:8]}-1"
        bldg_id = f"bldg-{tid[:8]}-main"
        flr_id = f"flr-{tid[:8]}-1"
        zone_id = f"zone-{tid[:8]}-a"
        sp_id = f"sp-{tid[:8]}-101"

        self.store.campuses[camp_id] = {
            "campus_id": camp_id,
            "tenant_id": tid,
            "name": (campus_name or f"{clean_name} Main Campus").strip(),
            "status": "ACTIVE",
        }
        self.store.buildings[bldg_id] = {
            "building_id": bldg_id,
            "tenant_id": tid,
            "campus_id": camp_id,
            "name": "Main Block",
            "operational_mode": "SHADOW_RECOMMEND",
            "status": "ACTIVE",
            "address": f"{clean_name} Campus",
            "latitude": 23.0365,
            "longitude": 72.5462,
            "entrance_landmark": "Main Entrance Lobby",
            "accessibility_notes": "Step-free entrance & main elevator",
            "corridor_layout": "Central Corridor",
        }
        self.store.floors[flr_id] = {
            "floor_id": flr_id, "tenant_id": tid, "building_id": bldg_id, "name": "Floor 1", "status": "ACTIVE"
        }
        self.store.zones[zone_id] = {
            "zone_id": zone_id, "tenant_id": tid, "floor_id": flr_id, "name": "Primary Wing", "status": "ACTIVE"
        }
        self.store.spaces[sp_id] = {
            "space_id": sp_id,
            "tenant_id": tid,
            "building_id": bldg_id,
            "floor_id": flr_id,
            "zone_id": zone_id,
            "code": "RM-101",
            "name": "Main Hall 101",
            "type": "lecture_hall",
            "capacity": 80,
            "exam_grade": True,
            "has_projector": True,
            "tags": ["projector"],
            "svg_path_id": f"svg-{sp_id}",
            "rect": {"x": 40, "y": 40, "w": 260, "h": 160},
            "bms_relay_id": None,
            "bms_exclusion_zone": False,
            "department": "General",
            "status": "ACTIVE",
        }
        self.store.space_live_state[sp_id] = {
            "space_id": sp_id,
            "tenant_id": tid,
            "is_occupied": False,
            "state_source": "CALENDAR_SYNC",
            "anon_device_count": 0,
            "occupied_until": None,
            "override_active": False,
            "ghost_candidate": False,
            "last_telemetry_at": iso_now(),
        }

        # Provision dedicated CMEK vault + default cloud connection
        vault = self.vault.ensure_tenant_vault(tid)
        self._seed_default_connection(tid)
        self.store.storage_connections[tid][0]["provider"] = provider

        if self.persistence is not None and hasattr(self.persistence, "ensure_tenant_isolated_db"):
            self.persistence.ensure_tenant_isolated_db(tid)

        self.store.emit_event(tid, "ORGANIZATION_PROVISIONED", {
            "tenant_id": tid,
            "deployment_tier": tier,
            "preferred_cloud": provider,
            "admin_seeded": bool(admin_email),
        })
        return {
            "organization": copy.deepcopy(org),
            "vault_summary": {
                "kms_provider": vault["kms_provider"],
                "kms_key_uri": vault["kms_key_uri"],
                "master_admin_access_default": "BLOCKED",
            },
            "storage_connection": self._public_connection_view(self.store.storage_connections[tid][0]),
            "starter_campus_id": camp_id,
            "starter_building_id": bldg_id,
            "starter_space_id": sp_id,
        }

    # ------------------------------------------------------------------
    # Cloud & On-Premise Storage Connection Management
    # ------------------------------------------------------------------
    @staticmethod
    def _public_connection_view(conn: Dict[str, Any]) -> Dict[str, Any]:
        view = copy.deepcopy(conn)
        enc = view.pop("encrypted_credentials", None)
        view["credentials_encrypted_with_cmek"] = bool(enc)
        return view

    def list_storage_connections(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
        emergency_grant_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        self._ensure_initialized()
        self.vault.assert_tenant_content_access(
            actor_role, actor_tenant_id, target_tenant_id,
            action="list_storage_connections", required_scope="storage_read",
            emergency_grant_id=emergency_grant_id,
        )
        conns = self.store.storage_connections.get(target_tenant_id, [])
        return {
            "tenant_id": target_tenant_id,
            "supported_providers": SUPPORTED_CLOUD_PROVIDERS,
            "connections": [self._public_connection_view(c) for c in conns],
        }

    def add_storage_connection(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
        name: str,
        provider: str,
        storage_scope: str = "ORG_CLOUD",
        bucket_or_container: str = "",
        region: str = "",
        endpoint_url: str = "",
        storage_account: str = "",
        project_id: str = "",
        auth_mode: str = "",
        credentials: Optional[Dict[str, Any]] = None,
        dedicated_db_dsn: str = "",
        set_primary: bool = False,
    ) -> Dict[str, Any]:
        self._ensure_initialized()
        self.vault.assert_tenant_content_access(
            actor_role, actor_tenant_id, target_tenant_id,
            action="add_storage_connection", required_scope="storage_admin",
            require_org_admin=True,
        )
        prov = provider.strip().upper()
        if prov not in SUPPORTED_CLOUD_PROVIDERS:
            raise ValueError(f"Unsupported provider '{prov}'. Supported: {sorted(SUPPORTED_CLOUD_PROVIDERS.keys())}.")

        spec = SUPPORTED_CLOUD_PROVIDERS[prov]
        fields = {
            "bucket_or_container": bucket_or_container.strip(),
            "region": region.strip(),
            "endpoint_url": endpoint_url.strip(),
            "storage_account": storage_account.strip(),
            "project_id": project_id.strip(),
        }
        missing = [f for f in spec["required_fields"] if not fields.get(f)]
        if missing:
            raise ValueError(f"Missing required fields for {prov}: {', '.join(missing)}.")

        if fields["endpoint_url"]:
            _validate_endpoint_ssrf(fields["endpoint_url"], allow_private_lan=(prov == "ON_PREMISE"))

        if prov == "AWS":
            fields["bucket_or_container"] = validate_s3_bucket_name(fields["bucket_or_container"])
            if not fields["endpoint_url"]:
                fields["region"] = validate_aws_region(fields["region"])
        elif prov == "S3_COMPATIBLE":
            fields["bucket_or_container"] = validate_s3_bucket_name(fields["bucket_or_container"])

        if dedicated_db_dsn.strip():
            dsn_low = dedicated_db_dsn.strip().lower()
            if not dsn_low.startswith(("postgres://", "postgresql://", "sqlite:///")):
                raise ValueError("Dedicated database DSN must be a PostgreSQL or SQLite connection string.")

        normalized_creds: Optional[Dict[str, Any]] = None
        credential_type = "NONE"
        if credentials:
            if prov in ("AWS", "S3_COMPATIBLE"):
                ak, sk, st = extract_aws_credentials(credentials)
                if (ak and not sk) or (sk and not ak):
                    raise ValueError(
                        f"{prov} credentials require both 'access_key_id' and 'secret_access_key' (plus optional 'session_token')."
                    )
                if ak and sk:
                    normalized_creds = {
                        "access_key_id": ak,
                        "secret_access_key": sk,
                    }
                    if st:
                        normalized_creds["session_token"] = st
                        credential_type = "TEMPORARY_STS"
                    else:
                        credential_type = "STATIC_ACCESS_KEY"
            else:
                normalized_creds = dict(credentials)
                credential_type = "CONFIGURED"

        secret_bundle: Dict[str, Any] = {}
        if normalized_creds:
            secret_bundle["credentials"] = normalized_creds
        if dedicated_db_dsn.strip():
            secret_bundle["dedicated_db_dsn"] = dedicated_db_dsn.strip()

        enc_creds = (
            self.vault.encrypt_tenant_json(target_tenant_id, secret_bundle, context_label="storage_credentials")
            if secret_bundle
            else None
        )

        conn_id = f"conn-{uuid.uuid4().hex[:8]}"
        conns = self.store.storage_connections.setdefault(target_tenant_id, [])
        if set_primary:
            for c in conns:
                c["is_primary"] = False

        is_local_managed = prov == "OMNISPACE_MANAGED_ISOLATED"
        record = {
            "connection_id": conn_id,
            "tenant_id": target_tenant_id,
            "name": name.strip() or f"{prov} Connection",
            "provider": prov,
            "storage_scope": storage_scope.strip().upper() or "ORG_CLOUD",
            "bucket_or_container": fields["bucket_or_container"],
            "region": fields["region"],
            "endpoint_url": fields["endpoint_url"],
            "storage_account": fields["storage_account"],
            "project_id": fields["project_id"],
            "auth_mode": auth_mode.strip().upper() or spec["auth_modes"][0],
            "dedicated_db_configured": bool(dedicated_db_dsn.strip()),
            "encrypted_credentials": enc_creds,
            "credential_type": credential_type,
            "status": "ACTIVE" if is_local_managed else "UNVERIFIED",
            "is_primary": bool(set_primary or len(conns) == 0),
            "created_at": iso_now(),
            "last_tested_at": iso_now() if is_local_managed else None,
        }
        conns.append(record)
        self.store.emit_event(target_tenant_id, "STORAGE_CONNECTION_ADDED", {
            "connection_id": conn_id,
            "provider": prov,
            "storage_scope": record["storage_scope"],
            "credential_type": credential_type,
        })
        return self._public_connection_view(record)

    def test_storage_connection(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
        connection_id: str,
        verify_mode: str = "live",
    ) -> Dict[str, Any]:
        self._ensure_initialized()
        self.vault.assert_tenant_content_access(
            actor_role, actor_tenant_id, target_tenant_id,
            action="test_storage_connection", required_scope="storage_read",
        )
        conns = self.store.storage_connections.get(target_tenant_id, [])
        conn = next((c for c in conns if c["connection_id"] == connection_id), None)
        if not conn:
            raise TenantIsolationError(f"Storage connection '{connection_id}' not found in tenant '{target_tenant_id}'.")

        prov = conn["provider"].strip().upper()
        endpoint_url = (conn.get("endpoint_url") or "").strip()
        if endpoint_url:
            _validate_endpoint_ssrf(endpoint_url, allow_private_lan=(prov == "ON_PREMISE"))

        cmek_ok = True
        decrypted_creds: Optional[Dict[str, Any]] = None
        if conn.get("encrypted_credentials"):
            # Verify tenant CMEK can cleanly decrypt stored credentials
            bundle = self.vault.decrypt_tenant_json(target_tenant_id, conn["encrypted_credentials"])
            if isinstance(bundle, dict):
                decrypted_creds = bundle.get("credentials")

        checked_at = iso_now()
        conn["last_tested_at"] = checked_at

        if prov == "OMNISPACE_MANAGED_ISOLATED":
            conn["status"] = "HEALTHY"
            return {
                "connection_id": connection_id,
                "tenant_id": target_tenant_id,
                "provider": prov,
                "status": "HEALTHY",
                "provider_connectivity_verified": True,
                "verification_mode": "LOCAL_ISOLATED_VAULT",
                "cmek_decryption_verified": cmek_ok,
                "ssrf_guard_passed": True,
                "checks": {"local_tenant_vault": {"ok": True}},
                "detail": "OmniSpace isolated tenant storage vault verified.",
                "checked_at": checked_at,
            }

        if prov in ("AWS", "S3_COMPATIBLE"):
            probe = verify_aws_connection(
                provider=prov,
                bucket=conn.get("bucket_or_container", ""),
                region=conn.get("region", ""),
                endpoint_url=endpoint_url,
                credentials=decrypted_creds,
                verify_mode=verify_mode,
                transport=self.http_transport,
            )
            conn["status"] = probe["status"]
            self.store.emit_event(target_tenant_id, "STORAGE_CONNECTION_TESTED", {
                "connection_id": connection_id,
                "provider": prov,
                "status": probe["status"],
                "provider_connectivity_verified": probe["provider_connectivity_verified"],
                "credential_type": probe["credential_type"],
            })
            result = {
                "connection_id": connection_id,
                "tenant_id": target_tenant_id,
                "provider": prov,
                "status": probe["status"],
                "provider_connectivity_verified": probe["provider_connectivity_verified"],
                "verification_mode": probe["verification_mode"],
                "credential_type": probe["credential_type"],
                "cmek_decryption_verified": cmek_ok,
                "ssrf_guard_passed": True,
                "checks": probe["checks"],
                "detail": probe["detail"],
                "checked_at": checked_at,
            }
            if "security_recommendation" in probe:
                result["security_recommendation"] = probe["security_recommendation"]
            return result

        # AZURE, GCP, ON_PREMISE: CMEK decryption & SSRF validated, but no live provider SDK probe yet.
        # Never falsely report HEALTHY without an actual provider check.
        conn["status"] = "UNVERIFIED"
        return {
            "connection_id": connection_id,
            "tenant_id": target_tenant_id,
            "provider": prov,
            "status": "UNVERIFIED",
            "provider_connectivity_verified": False,
            "verification_mode": "CMEK_ONLY_NO_LIVE_PROBE",
            "cmek_decryption_verified": cmek_ok,
            "ssrf_guard_passed": True,
            "checks": {},
            "detail": (
                f"Tenant CMEK decryption and SSRF checks passed, but live provider connectivity "
                f"verification is not yet implemented for {prov}."
            ),
            "checked_at": checked_at,
        }

    def delete_storage_connection(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
        connection_id: str,
    ) -> Dict[str, Any]:
        self._ensure_initialized()
        self.vault.assert_tenant_content_access(
            actor_role, actor_tenant_id, target_tenant_id,
            action="delete_storage_connection", required_scope="storage_admin",
            require_org_admin=True,
        )
        conns = self.store.storage_connections.get(target_tenant_id, [])
        before = len(conns)
        self.store.storage_connections[target_tenant_id] = [c for c in conns if c["connection_id"] != connection_id]
        if len(self.store.storage_connections[target_tenant_id]) == before:
            raise TenantIsolationError(f"Storage connection '{connection_id}' not found.")
        return {"deleted": True, "connection_id": connection_id}

    # ------------------------------------------------------------------
    # Per-Member Encrypted Personal Data Storage Vault
    # ------------------------------------------------------------------
    def _personal_vault_key(self, tenant_id: str, owner_id: str) -> str:
        norm_owner = owner_id.strip().lower()
        if not norm_owner:
            raise ValueError("owner_id (email or member handle) is required for Personal Data Storage.")
        return f"{tenant_id}::{norm_owner}"

    def list_personal_vault_items(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
        owner_id: str,
        requester_id: str,
    ) -> Dict[str, Any]:
        self._ensure_initialized()
        self.vault.assert_tenant_content_access(
            actor_role, actor_tenant_id, target_tenant_id,
            action="list_personal_vault", required_scope="personal_vault_read",
            actor_id=requester_id,
        )
        if requester_id.strip().lower() != owner_id.strip().lower():
            raise PermissionDeniedError(
                "Personal Data Storage is strictly private to its owner—other organisation members and Master Admins cannot view it."
            )
        vk = self._personal_vault_key(target_tenant_id, owner_id)
        encrypted_items = self.store.personal_vaults.get(vk, [])
        items = [self.vault.decrypt_tenant_json(target_tenant_id, item) for item in encrypted_items]
        return {"tenant_id": target_tenant_id, "owner_id": owner_id.strip().lower(), "items": items}

    def add_personal_vault_item(
        self,
        actor_role: str,
        actor_tenant_id: str,
        target_tenant_id: str,
        owner_id: str,
        requester_id: str,
        title: str,
        content: str,
        category: str = "NOTE",
        storage_connection_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        self._ensure_initialized()
        self.vault.assert_tenant_content_access(
            actor_role, actor_tenant_id, target_tenant_id,
            action="add_personal_vault_item", required_scope="personal_vault_write",
            actor_id=requester_id,
        )
        if requester_id.strip().lower() != owner_id.strip().lower():
            raise PermissionDeniedError("You can only write to your own Personal Data Storage.")
        item = {
            "item_id": f"pv-{uuid.uuid4().hex[:8]}",
            "tenant_id": target_tenant_id,
            "owner_id": owner_id.strip().lower(),
            "title": title.strip() or "Untitled Note",
            "content": content,
            "category": category.strip().upper() or "NOTE",
            "storage_connection_id": storage_connection_id or "personal-encrypted-vault",
            "created_at": iso_now(),
        }
        vk = self._personal_vault_key(target_tenant_id, owner_id)
        enc = self.vault.encrypt_tenant_json(target_tenant_id, item, context_label=f"personal_vault:{owner_id}")
        self.store.personal_vaults.setdefault(vk, []).insert(0, enc)
        return item
