"""
Who changed what: one line for every change by somebody signed in, every refusal, every download of a list, and every sign-in.

A line never holds what was typed or sent, only who, when, which request, what it was about and how it ended. The lines of an
institution form a chain: each one carries a seal made from the line before it and a key that only the server has. So a line
that is changed, removed or put in between directly in the database is noticed by check(). A sealed note of the first and the
last line (the head) shows when lines are missing at an end.

What it cannot show: a change by somebody who also has the server's secret, or the whole database being put back to an earlier
state. Against that, keep a copy of the list elsewhere: the spreadsheet, or a backup.
"""

from __future__ import annotations

import csv
import hashlib
import hmac
import io
import json
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from backend.core import PermissionDeniedError, iso_now
from backend.database import Session, transaction
from backend.platform_access import PLATFORM_ROLES
from backend.tenant_vault import server_secret

LOG, HEAD = "audit_trail", "audit_head"  # the head is a record that never comes into memory
READERS = PLATFORM_ROLES | {"CENTRAL_ADMIN", "ON_PREM_ADMIN", "PLATFORM_ADMIN"}  # the platform's team only where the admin let them in
SHOWN = 50


def line(tenant_id: str, who: str, role: str, did: str, about: Dict[str, Any], result: str, changed: Iterable[str] = ()) -> Dict[str, Any]:
    return {
        "tenant_id": tenant_id, "timestamp": iso_now(), "who": who, "role": role, "did": did,
        "about": {k: str(v)[:80] for k, v in about.items()}, "result": result, "changed": sorted(changed),
    }


def _key(tenant_id: str) -> bytes:
    return hmac.new(server_secret().encode(), f"audit:{tenant_id}".encode(), hashlib.sha256).digest()


def _seal(key: bytes, content: Dict[str, Any]) -> str:
    plain = json.dumps({k: v for k, v in content.items() if k != "seal"}, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hmac.new(key, plain.encode(), hashlib.sha256).hexdigest()


def _name_of(key: bytes) -> str:
    """Says which key was used, without saying anything about it."""
    return hmac.new(key, b"name", hashlib.sha256).hexdigest()[:12]


def _head(session: Session, tenant_id: str) -> Optional[Dict[str, Any]]:
    row = session.execute(
        "SELECT body FROM omnispace_records WHERE tenant_id = ? AND collection = ? AND record_id = 'head'", (tenant_id, HEAD)).fetchone()
    return session.loads(row[0]) if row and row[0] is not None else None


def _new_head(key: bytes, first: int, last: int, seal: str) -> Dict[str, Any]:
    head = {"first": first, "last": last, "last_seal": seal, "key": _name_of(key)}
    return {**head, "seal": _seal(key, head)}


def chain(session: Session, tenant_id: str, entries: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], Optional[Dict[str, Any]]]:
    """The new lines with their seals, and the new head. Called while the institution's turn is held, so nobody else adds one."""
    new = [e for e in entries if "seal" not in e]  # those of a backup that is put back have theirs
    if not new:
        return entries, None
    key, head = _key(tenant_id), _head(session, tenant_id) or {"first": 1, "last": 0, "last_seal": ""}
    number, before = int(head["last"]), str(head["last_seal"])
    sealed = []
    for entry in new:
        number += 1
        entry = {**entry, "number": number, "after": before, "key": _name_of(key)}
        before = _seal(key, entry)
        sealed.append({**entry, "seal": before})
    return [e for e in entries if "seal" in e] + sealed, _new_head(key, int(head["first"]), number, before)


def may_go(session: Session, tenant_id: str, last_id: int) -> bool:
    """
    Whether the oldest lines, up to this one, can be removed because they are past their time. If so, the note says where the list
    begins from now on. Not if a line is missing there or was changed: then everything stays, and check() goes on saying so.
    """
    key, head = _key(tenant_id), _head(session, tenant_id)
    if head is None or head["key"] == _name_of(key) and not hmac.compare_digest(_seal(key, head), str(head["seal"])):
        return False
    number, before, after = int(head["first"]) - 1, "", 0
    while after < last_id:
        rows = session.execute(
            "SELECT id, body FROM omnispace_logs WHERE tenant_id = ? AND collection = ? AND id > ? AND id <= ? ORDER BY id LIMIT 1000", (tenant_id, LOG, after, last_id)).fetchall()
        if not rows:
            break
        for row_id, body in rows:
            entry, number, after = session.loads(body), number + 1, row_id
            if entry.get("number") != number or before and entry.get("after") != before:
                return False
            if entry.get("key") == _name_of(key) and not hmac.compare_digest(_seal(key, entry), str(entry.get("seal", ""))):
                return False
            before = str(entry.get("seal", ""))
    if number < int(head["first"]):
        return False
    session.execute(
        "UPDATE omnispace_records SET body = ? WHERE tenant_id = ? AND collection = 'audit_head' AND record_id = 'head'",
        (json.dumps(_new_head(key, number + 1, int(head["last"]), str(head["last_seal"]))), tenant_id))
    return True


class AuditTrail:
    def __init__(self, persistence: Any) -> None:
        self.persistence = persistence

    @staticmethod
    def _may(role: str) -> None:
        if role not in READERS:
            raise PermissionDeniedError("Only admins can see who changed what.")

    def _pages(self, session: Session, tenant_id: str, after: int = 0) -> Iterable[Dict[str, Any]]:
        """All lines, oldest first, a thousand at a time."""
        while True:
            rows = session.execute(
                "SELECT id, body FROM omnispace_logs WHERE tenant_id = ? AND collection = ? AND id > ? ORDER BY id LIMIT 1000", (tenant_id, LOG, after)).fetchall()
            for _, body in rows:
                yield session.loads(body)
            if len(rows) < 1000:
                return
            after = rows[-1][0]

    def page(self, tenant_id: str, role: str, before: Optional[int] = None, search: str = "") -> Dict[str, Any]:
        """The newest lines, or those older than `before`."""
        self._may(role)
        found: List[Dict[str, Any]] = []
        wanted = search.strip().lower()
        with transaction(self.persistence.database) as session:
            session.name_institution(tenant_id)
            last = before if before is not None else 2**62
            while len(found) < SHOWN:
                rows = session.execute(
                    "SELECT id, body FROM omnispace_logs WHERE tenant_id = ? AND collection = ? AND id < ? ORDER BY id DESC LIMIT 500", (tenant_id, LOG, last)).fetchall()
                for row_id, body in rows:
                    entry, last = session.loads(body), row_id
                    if not wanted or wanted in f"{entry['who']} {entry['did']} {' '.join(entry['about'].values())} {entry['result']} {' '.join(entry['changed'])}".lower():
                        found.append({k: v for k, v in entry.items() if k not in ("seal", "after", "key", "tenant_id")})
                        if len(found) == SHOWN:
                            break
                if len(rows) < 500:
                    break
        return {"lines": found, "older": last if len(found) == SHOWN else None}

    def check(self, tenant_id: str, role: str) -> Dict[str, Any]:
        """Goes through the whole chain and says in words what is wrong, if anything is."""
        self._may(role)
        key = _key(tenant_id)
        mine = _name_of(key)
        with self.persistence.steady_view() as session:
            session.name_institution(tenant_id)
            head = _head(session, tenant_id)
            count, number, before, first, other_key = 0, None, "", None, 0
            problems: List[str] = []
            for entry in self._pages(session, tenant_id):
                count += 1
                now = int(entry.get("number", 0))
                if number is None:
                    first = now
                elif now != number + 1 or entry.get("after") != before:
                    problems.append(f"Between line {number} and line {now} something is missing, was put in or was changed.")
                if entry.get("key") != mine:
                    other_key += 1  # sealed with another secret: its own seal cannot be checked, its place can
                elif not hmac.compare_digest(_seal(key, entry), str(entry.get("seal", ""))):
                    problems.append(f"Line {now} ({entry.get('timestamp', '')[:16].replace('T', ' ')} UTC) was changed.")
                number, before = now, str(entry.get("seal", ""))
                if len(problems) >= 20:
                    break
            session.name_institution("")
        if head is None:
            if count:
                problems.append("The note of the first and the last line is missing.")
        elif head["key"] == mine and not hmac.compare_digest(_seal(key, head), str(head["seal"])):
            problems.append("The note of the first and the last line was changed.")
        elif len(problems) < 20:
            if (number or 0) != head["last"] or before != head["last_seal"]:
                problems.append(f"The newest lines are missing: the last one should be line {head['last']}.")
            if count and first != head["first"]:
                problems.append(f"The oldest lines are missing: the first one should be line {head['first']}.")
        unsure = other_key + (1 if head is not None and head["key"] != mine else 0)
        note = f"{other_key} lines were sealed with an earlier secret of this server, or on another one. Only their order could be checked." if other_key else (
            "The note of the first and the last line was sealed with an earlier secret of this server. It could not be checked." if unsure else "")
        # `fine` only if every seal was checked. Whoever changes a line could also write down that its seal is of another secret.
        return {"lines": count, "fine": not problems and not unsure, "unchecked": other_key, "problems": problems, "note": note, "checked_at": iso_now()}

    def as_csv(self, tenant_id: str, role: str) -> str:
        self._may(role)
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(["Line", "Time (UTC)", "Who", "Role", "Request", "About", "Result", "Changed", "Seal"])
        with self.persistence.steady_view() as session:
            session.name_institution(tenant_id)
            for e in self._pages(session, tenant_id):
                cells = [e.get("number"), e["timestamp"], e["who"], e["role"], e["did"], "; ".join(f"{k}={v}" for k, v in e["about"].items()), e["result"], ", ".join(e["changed"]), e.get("seal")]
                writer.writerow([f"'{c}" if isinstance(c, str) and c[:1] in "=+-@\t\r" else c for c in cells])  # a spreadsheet would run it as a formula
            session.name_institution("")
        return "\ufeff" + out.getvalue()


def of_request(claims: Dict[str, Any], tenant_id: str, method: str, route: str, about: Dict[str, Any], status: int, changed: Set[str], download: bool) -> Optional[Dict[str, Any]]:
    """The line for a request, or None if it is not worth one: it changed nothing, was allowed, and handed out no list."""
    if status == 403:
        result = "refused"
    elif status < 400 and changed:
        result = "done"
    elif status < 400 and download:
        result = "downloaded"
    else:
        return None
    return line(tenant_id, str(claims.get("email") or claims.get("sub") or ""), str(claims.get("role") or ""), f"{method} {route}", about, result, changed)
