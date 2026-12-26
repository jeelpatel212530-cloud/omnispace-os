"""The settings for a copy of OmniSpace in an institution's own cloud pass the app's own start-up checks."""

import importlib.util
import re
from pathlib import Path

import yaml

from backend.config import load_settings

ROOT = Path(__file__).resolve().parent.parent
COMPOSE = yaml.safe_load((ROOT / "deploy/own-cloud/docker-compose.yml").read_text())


def new_server():
    spec = importlib.util.spec_from_file_location("new_server", ROOT / "scripts/new_server.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_settings_it_makes_are_accepted() -> None:
    made = new_server().settings({"OMNISPACE_DOMAIN": "https://omnispace.college.example/", "DATABASE_URL": "postgresql://a:b@db/x", "ADMIN_EMAILS": "a@college.example", "GOOGLE_CLIENT_ID": "", "GOOGLE_CLIENT_SECRET": ""})
    env = {**made, **COMPOSE["services"]["omnispace"]["environment"], "OMNISPACE_LICENSE_PUBLIC_KEY_PATH": str(ROOT / "deploy/keys/omnispace_license_pub.pem")}
    checked = load_settings(env)
    assert checked.deploy_mode == "byoc"
    assert checked.validate_startup_security(strict=True)["warnings"] == []
    assert made["GOOGLE_REDIRECT_URI"] == "https://omnispace.college.example/api/auth/callback"
    assert len({made[n] for n in ("JWT_SECRET", "CONNECTOR_API_KEY", "DATA_ENCRYPTION_SECRET", "BACKUP_KEY")}) == 4


def test_it_never_overwrites_secrets(tmp_path, monkeypatch, capsys) -> None:
    module = new_server()
    file = tmp_path / ".env"
    monkeypatch.setattr(module, "FILE", file)
    answers = iter(["omnispace.college.example", "postgresql://a:b@db/x", "a@college.example", "", ""])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    assert module.main() == 0
    first = file.read_text()
    assert file.stat().st_mode & 0o777 == 0o600
    assert module.main() == 1 and file.read_text() == first


def test_nothing_but_the_web_server_is_open_and_images_are_pinned() -> None:
    assert [name for name, s in COMPOSE["services"].items() if "ports" in s] == ["caddy"]
    onprem = (ROOT / "docker-compose.onprem.yml").read_text()
    for service in COMPOSE["services"].values():
        if "image" in service:
            assert re.search(r"@sha256:[0-9a-f]{64}$", service["image"]) and service["image"] in onprem
