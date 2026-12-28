"""An institution's keys do not sit next to its data, and a backup can really be put back."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from backend import backup
from backend.core import OmniSpaceStore, PermissionDeniedError, iso_now
from backend.governance import GovernanceEngine
from backend.org_workspace import OrgWorkspaceEngine
from backend.persistence import PersistenceManager
from backend.stage6_hardening import DatabaseBackupVerifier
from backend.storage_connectors import StorageAndOrgProvisioningEngine
from backend.tenant_vault import ProtectedDataLockedError, TenantVaultEngine, aead_encrypt, server_secret
from tests.test_saving import old_text

ROOT = Path(__file__).resolve().parent.parent
HOME, OTHER = "horizon-univ", "apex-coaching"
OLD_CAMPUS = "test-campus-university"  # in the text saved by the version before rows
SECRET, NEW_SECRET, KEY = "s" * 20 + "4fJ2" * 5, "n" * 20 + "9qLx" * 5, "b" * 20 + "7Tz1" * 5


@pytest.fixture(autouse=True)
def secrets_in_the_environment(monkeypatch):
    monkeypatch.setenv("DATA_ENCRYPTION_SECRET", SECRET)
    monkeypatch.setenv("BACKUP_KEY", KEY)


def open_db(tmp_path, name="store") -> PersistenceManager:
    return PersistenceManager(database_url="", sqlite_path=str(tmp_path / f"{name}.db"))


def started(db) -> tuple:
    """The parts of the app these tests need, started on this database as the server does it."""
    from backend.layout import current_work

    store = OmniSpaceStore()
    work = db.start(store)
    token = current_work.set(work)
    GovernanceEngine(store)
    vault = TenantVaultEngine(store, make_backup=lambda tenant: backup.make(db, tenant))
    workspace, storage = OrgWorkspaceEngine(store, vault), StorageAndOrgProvisioningEngine(store, vault)
    work.finish()
    current_work.reset(token)
    db.seal_old_records()
    return store, vault, workspace, storage


def run(script: str, *args, db: Path, **env) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / script), *map(str, args)], capture_output=True, text=True,
        env={**os.environ, "DATABASE_URL": "", "OMNISPACE_SQLITE_PATH": str(db), **env},
    )


# ------------------------------------------------------------------
# Encryption
# ------------------------------------------------------------------
def test_protected_data_is_readable_after_a_restart_but_not_without_the_secret(tmp_path, monkeypatch) -> None:
    db = open_db(tmp_path)
    store, vault, workspace, _ = started(db)
    with db.change(store, HOME):
        vault.rotate_tenant_key("CENTRAL_ADMIN", HOME, HOME)
        workspace.create_task("CENTRAL_ADMIN", HOME, HOME, title="Written with the second key")

    _, vault, workspace, _ = started(open_db(tmp_path))
    titles = [t["title"] for t in workspace.get_workspace_bundle("CENTRAL_ADMIN", HOME, HOME)["tasks"]]
    assert "Written with the second key" in titles and len(titles) > 1
    assert vault.problems() == []

    monkeypatch.setenv("DATA_ENCRYPTION_SECRET", NEW_SECRET)
    _, vault, workspace, _ = started(open_db(tmp_path))
    with pytest.raises(ProtectedDataLockedError, match="reencrypt"):
        workspace.get_workspace_bundle("CENTRAL_ADMIN", HOME, HOME)
    assert "2 institution(s)" in vault.problems()[0]


def test_changing_the_secret_needs_only_the_command(tmp_path, monkeypatch) -> None:
    file = tmp_path / "store.db"
    started(open_db(tmp_path))
    wrong = run("reencrypt.py", db=file, DATA_ENCRYPTION_SECRET=NEW_SECRET, OLD_SECRET="not the old one")
    assert wrong.returncode == 1 and "Nothing was changed" in wrong.stderr
    for expected in ("done", "already uses the present secret"):
        done = run("reencrypt.py", db=file, DATA_ENCRYPTION_SECRET=NEW_SECRET, OLD_SECRET=SECRET)
        assert done.returncode == 0 and f"{HOME}: {expected}" in done.stdout, done.stderr
    monkeypatch.setenv("DATA_ENCRYPTION_SECRET", NEW_SECRET)
    _, _, workspace, _ = started(open_db(tmp_path))
    assert workspace.get_workspace_bundle("CENTRAL_ADMIN", HOME, HOME)["tasks"]


def test_without_its_own_secret_the_login_secret_is_used(monkeypatch) -> None:
    monkeypatch.delenv("DATA_ENCRYPTION_SECRET")
    monkeypatch.setenv("JWT_SECRET", "the login secret")
    assert server_secret() == "the login secret"


def put_old_text(db) -> None:
    with db._db() as session:
        session.execute("INSERT INTO omnispace_state_store (state_key, payload) VALUES ('primary_snapshot', ?)", (old_text(),))


def test_data_encrypted_the_old_way_is_read_and_moved_to_a_new_key(tmp_path) -> None:
    db = open_db(tmp_path)
    put_old_text(db)
    old = json.loads(old_text())
    for _ in range(2):  # the first start moves it, the second finds it moved
        store, vault, workspace, storage = started(db)
        assert "keys" in store.tenant_vaults[OLD_CAMPUS] and "wrapped_dek" not in store.tenant_vaults[OLD_CAMPUS]
        bundle = workspace.get_workspace_bundle("CENTRAL_ADMIN", OLD_CAMPUS, OLD_CAMPUS)
        assert "Check every room code against the door sign" in [t["title"] for t in bundle["tasks"]]
        assert "Handbook" in [m["title"] for m in bundle["reading_materials"]]
        student = "student@test.invalid"
        notes = storage.list_personal_vault_items("STANDARD_USER", OLD_CAMPUS, OLD_CAMPUS, student, student)["items"]
        assert [n["content"] for n in notes] == ["only mine"]
        bucket = next(c for c in store.storage_connections[OLD_CAMPUS] if c["encrypted_credentials"])
        assert vault.decrypt_tenant_json(OLD_CAMPUS, bucket["encrypted_credentials"])["credentials"]["access_key_id"] == "AKIAEXAMPLE"
        assert vault.problems() == []
    assert store.org_workspaces_data[OLD_CAMPUS]["envelope"] != old["org_workspaces_data"][OLD_CAMPUS]["envelope"]


def lock_with_a_passphrase(vault: dict, passphrase: str) -> None:
    """What the app did until December 2026 when an admin set one."""
    import hashlib

    from backend.tenant_vault import aead_decrypt

    def wrapping_key(material: str) -> bytes:
        return hashlib.pbkdf2_hmac("sha256", material.encode(), bytes.fromhex(vault["salt_hex"]), 60000, dklen=32)

    aad = f"wrap:{vault['tenant_id']}:v{vault['key_version']}".encode()
    key = aead_decrypt(wrapping_key(f"tenant-cmek::{vault['tenant_id']}::{vault['kms_key_uri']}"), vault["wrapped_dek"], aad)
    vault["wrapped_dek"] = aead_encrypt(wrapping_key(passphrase), key, aad)


def test_data_locked_with_a_forgotten_passphrase_does_not_stop_the_app_and_can_be_opened(tmp_path) -> None:
    db = open_db(tmp_path)
    old = json.loads(old_text())
    lock_with_a_passphrase(old["tenant_vaults"][OLD_CAMPUS], "monsoon")
    with db._db() as session:
        session.execute("INSERT INTO omnispace_state_store (state_key, payload) VALUES ('primary_snapshot', ?)", (json.dumps(old),))
    _, vault, workspace, _ = started(db)
    assert "1 institution(s)" in vault.problems()[0]
    with pytest.raises(ProtectedDataLockedError, match="passphrase"):
        workspace.get_workspace_bundle("CENTRAL_ADMIN", OLD_CAMPUS, OLD_CAMPUS)

    done = run("reencrypt.py", "--institution", OLD_CAMPUS, db=tmp_path / "store.db", OLD_PASSPHRASE="monsoon")
    assert done.returncode == 0, done.stderr
    _, vault, workspace, _ = started(db)
    assert vault.problems() == [] and workspace.get_workspace_bundle("CENTRAL_ADMIN", OLD_CAMPUS, OLD_CAMPUS)["tasks"]


@pytest.mark.parametrize("service, key", [
    ("AWS_KMS", "alias/horizon-org-cmek"), ("AZURE_KEY_VAULT", "https://x.vault.azure.net/keys/k"),
    ("GCP_CLOUD_KMS", "projects/p/locations/l/keyRings/r/cryptoKeys/k"), ("HASHICORP_VAULT", "transit/keys/k"),
])
def test_a_key_service_that_is_not_connected_is_refused(tmp_path, service, key) -> None:
    store, vault, _, _ = started(open_db(tmp_path))
    before = json.dumps(store.tenant_vaults[HOME])
    with pytest.raises(ValueError, match="^Not available yet"):
        vault.configure_cmek("CENTRAL_ADMIN", HOME, HOME, service, key)
    assert json.dumps(store.tenant_vaults[HOME]) == before
    assert vault.get_vault_status("CENTRAL_ADMIN", HOME, HOME)["cmek_customer_managed"] is False


# ------------------------------------------------------------------
# Backup and restore
# ------------------------------------------------------------------
def content(db, institution=None) -> dict:
    with db.steady_view() as session:
        return backup.read_all(session, institution)


def account(email: str, tenant_id: str) -> dict:
    return {"email": email, "sub": email, "name": email, "tenant_id": tenant_id, "role": "CENTRAL_ADMIN", "last_login_at": iso_now()}


@pytest.fixture
def filled(tmp_path) -> PersistenceManager:
    """The old test campus with accounts, a door tablet and a session that was signed out."""
    db = open_db(tmp_path)
    put_old_text(db)
    started(db)
    for email, tenant in (("asha@campus.edu", OLD_CAMPUS), ("ravi@horizon.edu", HOME)):
        db.upsert_user(account(email, tenant))
    db.store_kiosk_token({"token_id": "k1", "tenant_id": OLD_CAMPUS, "space_id": "s", "token_hash": "h", "expires_at": iso_now()})
    db.store_idempotency_result(OLD_CAMPUS, "tap-9", {"ok": True})
    db.revoke_token("jti-1", 4102444800)
    return db


def test_back_up_wipe_restore_identical(filled, tmp_path) -> None:
    before = content(filled)
    made = run("backup.py", "--to", tmp_path / "copies", db=tmp_path / "store.db")
    assert made.returncode == 0, made.stderr
    file = next((tmp_path / "copies").iterdir())
    assert file.stat().st_mode & 0o077 == 0
    for readable in ("asha@campus.edu", KEY, SECRET, "Data Structures"):
        assert readable not in file.read_text(encoding="utf-8")

    empty = open_db(tmp_path, "new")
    done = run("restore.py", file, db=tmp_path / "new.db")
    assert done.returncode == 0 and "identical" in done.stdout, done.stderr
    assert content(empty) == before
    _, vault, workspace, _ = started(empty)
    assert vault.problems() == [] and workspace.get_workspace_bundle("CENTRAL_ADMIN", OLD_CAMPUS, OLD_CAMPUS)["tasks"]

    refused = run("restore.py", file, db=tmp_path / "new.db")
    assert refused.returncode == 1 and "--replace" in refused.stderr


def test_one_institution_is_restored_without_touching_another(filled, tmp_path) -> None:
    store = OmniSpaceStore()
    filled.load_store(store)
    document = TenantVaultEngine(store, make_backup=lambda tenant: backup.make(filled, tenant)).export_encrypted_backup(
        "CENTRAL_ADMIN", OLD_CAMPUS, OLD_CAMPUS
    )
    held = {row[1] for row in backup.open_backup(document)["records"]}
    assert {"schedules", "governance_state", "floors", "work_orders", "spaces", "gatepasses"} <= held
    assert document["institutions"] == [OLD_CAMPUS]
    before = content(filled, OLD_CAMPUS)
    classes = sum(row[1] == "schedules" for row in before["records"])

    with filled.change(store):
        for key in [k for k, v in store.schedules.items() if v["tenant_id"] == OLD_CAMPUS]:
            del store.schedules[key]
        store.governance_state["org_members"][OLD_CAMPUS].clear()
        store.spaces["sp-lh204"]["name"] = "Changed at the other institution since"
    filled.delete_user("asha@campus.edu")
    other = content(filled, HOME)

    with pytest.raises(backup.BackupError, match="--replace"):
        backup.restore(filled, document)
    backup.restore(filled, document, replace=True)
    assert content(filled, OLD_CAMPUS) == before
    assert content(filled, HOME) == other
    filled.refresh(store)  # a worker that was running all along
    assert sum(v["tenant_id"] == OLD_CAMPUS for v in store.schedules.values()) == classes > 400
    assert store.spaces["sp-lh204"]["name"] == "Changed at the other institution since"


def test_one_institution_can_start_a_new_database(filled, tmp_path) -> None:
    document = backup.make(filled)
    new = open_db(tmp_path, "new")
    backup.restore(new, document, OLD_CAMPUS)
    store, _, _, _ = started(new)
    assert content(new, OLD_CAMPUS) == content(filled, OLD_CAMPUS)
    assert {m["email"] for m in store.governance_state["org_members"][OLD_CAMPUS]} >= {"student@test.invalid"}


def test_a_changed_file_or_a_wrong_key_restores_nothing(filled, tmp_path, monkeypatch) -> None:
    document = backup.make(filled)
    new = open_db(tmp_path, "new")
    with pytest.raises(backup.BackupError, match="file was changed"):
        backup.restore(new, {**document, "record_count": 1})
    monkeypatch.setenv("BACKUP_KEY", NEW_SECRET)
    with pytest.raises(backup.BackupError, match="BACKUP_KEY"):
        backup.restore(new, document)
    monkeypatch.delenv("BACKUP_KEY")
    with pytest.raises(backup.BackupError, match="not set up"):
        backup.make(filled)
    assert content(new)["records"] == []


def test_the_daily_backup_is_checked_and_old_files_go(filled, tmp_path, monkeypatch) -> None:
    folder = tmp_path / "copies"
    daily = DatabaseBackupVerifier(filled, folder)
    monkeypatch.setattr(daily, "KEEP_FILES", 2)
    made = [daily.daily()["snapshot_id"] for _ in range(3)]
    assert [f["snapshot_id"] for f in daily.list_snapshots()["snapshots"]] == made[:0:-1]
    checked = daily.verify_restore()
    assert checked["verified"] and checked["restored"]["records"] == checked["record_count"]
    with pytest.raises(ValueError, match="BACKUP_DIR"):
        DatabaseBackupVerifier(filled, None).create_snapshot()


def test_the_other_institutions_file_stays_closed_to_the_platform_team(filled) -> None:
    from backend.core import PermissionDeniedError

    store = OmniSpaceStore()
    filled.load_store(store)
    vault = TenantVaultEngine(store, make_backup=lambda tenant: pytest.fail("a backup was made"))
    for role, tenant in (("MASTER_OWNER", OLD_CAMPUS), ("CENTRAL_ADMIN", OTHER), ("FACILITY_MANAGER", OLD_CAMPUS)):
        with pytest.raises(PermissionDeniedError):
            vault.export_encrypted_backup(role, tenant, OLD_CAMPUS)


# ------------------------------------------------------------------
# Moving an institution to a server of its own
# ------------------------------------------------------------------
def test_an_institution_moves_to_another_server_without_this_servers_secrets(filled, tmp_path, monkeypatch) -> None:
    document, move_key = backup.make_move_file(filled, HOME)
    file = tmp_path / "move.json"
    file.write_text(json.dumps(document))
    assert move_key not in file.read_text() and SECRET not in file.read_text()

    monkeypatch.delenv("BACKUP_KEY")  # the new server knows neither of the old one's secrets
    new = {"DATA_ENCRYPTION_SECRET": NEW_SECRET, "OMNISPACE_TESTING": "true"}
    target = tmp_path / "their-server.db"
    for key, message in (("", "Set MOVE_KEY"), ("AAAA-" * 8, "MOVE_KEY is not the one")):
        refused = run("restore.py", file, db=target, MOVE_KEY=key, **new)
        assert refused.returncode == 1 and message in refused.stderr
    done = run("restore.py", file, db=target, MOVE_KEY=move_key, **new)
    assert done.returncode == 0 and "DATA_ENCRYPTION_SECRET" not in done.stdout, done.stderr

    monkeypatch.setenv("DATA_ENCRYPTION_SECRET", NEW_SECRET)
    store, vault, workspace, _ = started(open_db(tmp_path, "their-server"))
    assert vault.problems() == [] and workspace.get_workspace_bundle("CENTRAL_ADMIN", HOME, HOME)["tasks"]
    assert HOME in store.organizations and OLD_CAMPUS not in store.organizations


def test_only_the_institutions_own_admin_gets_the_move_file(filled) -> None:
    store = OmniSpaceStore()
    filled.load_store(store)
    vault = TenantVaultEngine(store, make_move_file=lambda tenant: pytest.fail("a file was made"))
    for role in ("MASTER_OWNER", "MASTER_ADMIN", "FACILITY_MANAGER", "INSTRUCTOR"):
        with pytest.raises(PermissionDeniedError):
            vault.export_move_file(role, HOME)
