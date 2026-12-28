"""Only packages that were looked at get onto a server: every one with its version and fingerprint, also those that others bring along."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def name(text: str) -> str:
    return re.split(r"[\[<>=!~; ]", text, maxsplit=1)[0].lower().replace("_", "-")


def listed(file: str) -> set:
    return {name(line) for line in (ROOT / file).read_text().splitlines() if line.strip() and line[0] not in "#-"}


def locked(file: str) -> dict:
    """package -> its lines"""
    text = re.sub(r"^\s*#.*\n", "", (ROOT / file).read_text(), flags=re.M)
    return {name(entry): entry for entry in re.split(r"\n(?=[A-Za-z])", text.strip())}


@pytest.mark.parametrize(("lock", "sources"), [("requirements.lock", ("requirements.txt",)), ("requirements-dev.lock", ("requirements.txt", "requirements-dev.txt"))])
def test_every_package_has_a_version_and_a_fingerprint(lock: str, sources: tuple) -> None:
    packages = locked(lock)
    for package, entry in packages.items():
        assert re.match(r"[\w.-]+==[\w.]+", entry) and "--hash=sha256:" in entry, package
    assert set().union(*map(listed, sources)) <= packages.keys()
    assert {"starlette", "anyio", "pydantic-core", "cffi", "uvloop", "h11"} <= packages.keys()  # nobody asked for these by name


def test_the_tests_run_with_the_versions_of_the_server() -> None:
    server, tests = locked("requirements.lock"), locked("requirements-dev.lock")
    assert {p: e.split(" ")[0] for p, e in server.items()} == {p: tests[p].split(" ")[0] for p in server}


def test_servers_and_checks_install_nothing_else() -> None:
    assert re.search(r"^RUN pip install .*--require-hashes .*-r requirements\.lock$", (ROOT / "Dockerfile").read_text(), re.M)
    checks = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    installs = [line for line in checks.splitlines() if re.search(r"pip install .*-r ", line)]
    assert installs and all("--require-hashes" in line and ".lock" in line for line in installs)
    assert "|| pip-audit" not in checks  # a finding must not be hidden by asking again in another way
