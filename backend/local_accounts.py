"""
Signing in with a password, for an institution's own server that has no internet or no Google accounts (review finding D16).

Off unless LOCAL_ACCOUNTS=true, and never on a shared server. An admin makes a code for somebody on the list of people, and
gives it to them personally. With it they choose their own password, so no admin ever knows one. The first admin uses
FIRST_ADMIN_CODE from the settings of the server, which stops working once any of the first admins has a password.

Passwords and codes are kept only as scrypt hashes. A code belongs to one entry on the list of people of one institution, and a
password to one account (account_id): someone who was removed and is invited again, here or elsewhere, needs a new code. A new
password ends every session that is still open.

Wrong tries are counted for each sender apart, so that a stranger who knows an address keeps only themselves out. Many senders
together make every browser wait that has not signed in with this address before: one that has carries a sign of it in a cookie.
The count is kept with the password, so that every worker knows it, also after a new start.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import threading
import time
from datetime import timedelta
from typing import Any, Dict, List, Mapping, Optional, Tuple

from backend import audit_trail
from backend.auth import AuthError
from backend.core import iso_now, parse_iso, utc_now
from backend.outbound import own_server

N, R, P = 2**15, 8, 3  # what OWASP advises for scrypt: 32 MB and about a fifth of a second
SHORTEST = 10
LONGEST = 200
CODE_DAYS = 3
TRIES, PAUSE_SECONDS = 8, 900
TRIES_OF_ALL = 40  # by all senders together that have not signed in with this address before
A_REFUSAL_TAKES = 0.8  # seconds, always the same, so that the time does not tell whether there is such a person
WRONG = "The address or the password is not right."
WRONG_CODE = "This code is not right or no longer valid. Ask your admin for a new one."


def hashed(secret: str) -> str:
    salt = secrets.token_bytes(16)
    return "$".join(["scrypt", str(N), str(R), str(P), base64.b64encode(salt).decode(), base64.b64encode(_scrypt(secret, salt, N, R, P)).decode()])


def _scrypt(secret: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(secret.encode(), salt=salt, n=n, r=r, p=p, maxmem=256 * n * r, dklen=32)


def matches(secret: str, saved: str) -> bool:
    _, n, r, p, salt, key = saved.split("$")
    return secrets.compare_digest(_scrypt(secret, base64.b64decode(salt), int(n), int(r), int(p)), base64.b64decode(key))


NOBODY = hashed(secrets.token_hex(16))  # compared with when there is no such person, so that the time does not tell


def check_password(password: str, email: str) -> None:
    if len(password) < SHORTEST:
        raise ValueError(f"Choose a password with at least {SHORTEST} characters. A few words in a row are easy to remember.")
    if len(set(password)) < 5 or email.split("@")[0].lower() in password.lower():
        raise ValueError("This password is too easy to guess. Choose one without your address in it, and not the same character over and over.")


class PausedError(AuthError):
    """Not looked at, because of too many wrong tries before."""


def _without_tries(saved: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """A stranger's wrong try in the same moment changes nothing for whoever has the right password."""
    return {k: v for k, v in (saved or {}).items() if k != "tries"}


class LocalAccounts:
    def __init__(self, auth: Any, persistence: Any, governance: Any, env: Optional[Mapping[str, str]] = None) -> None:
        env = os.environ if env is None else env
        self.auth, self.persistence, self.governance = auth, persistence, governance
        self.on = env.get("LOCAL_ACCOUNTS", "").strip().lower() == "true" and own_server()
        self.first_code = env.get("FIRST_ADMIN_CODE", "").strip()
        self._wrong: Dict[str, Dict[str, List[float]]] = {}  # address -> sender or known browser -> when
        self._lock = threading.Lock()

    # -- too many tries -------------------------------------------------
    def _sign(self, email: str, device: str) -> str:
        return hmac.new(self.auth.jwt_secret.encode(), f"known:{email}:{device}".encode(), hashlib.sha256).hexdigest()[:32]

    def cookie_name(self, email: str) -> str:
        return f"omnispace_known_{hashlib.sha256(email.strip().lower().encode()).hexdigest()[:8]}"

    def known_browser(self, email: str) -> str:
        """For the cookie of a browser that has signed in with this address."""
        device = secrets.token_hex(8)
        return f"{device}.{self._sign(email.strip().lower(), device)}"

    def _from(self, email: str, sender: str, cookie: str) -> str:
        device, _, sign = cookie.partition(".")
        return f"known:{device}" if device and hmac.compare_digest(sign.encode(), self._sign(email, device).encode()) else f"new:{sender}"

    def _check_tries(self, email: str, by: str, with_code: bool, saved: Dict[str, Any]) -> None:
        """Counts this try before it is looked at, so that many at the same moment do not all get through."""
        now = time.time()
        with self._lock:
            if len(self._wrong) > 10_000:
                self._wrong = {e: t for e, t in self._wrong.items() if any(at[-1] > now - PAUSE_SECONDS for at in t.values())}
            here, elsewhere = self._wrong.get(email, {}), saved.get("tries") or {}
            recent = {who: [t for t in sorted({*here.get(who, ()), *elsewhere.get(who, ())}) if t > now - PAUSE_SECONDS] for who in {*here, *elsewhere}}
            recent = {who: times for who, times in recent.items() if times}
            of_all = sum(len(times) for who, times in recent.items() if who.startswith("new:"))
            # A code cannot be guessed, so many strangers cannot keep somebody with a new code out either.
            if len(recent.get(by, ())) >= TRIES or of_all >= TRIES_OF_ALL and by.startswith("new:") and not with_code:
                raise PausedError("Too many wrong tries. Wait 15 minutes, or ask your admin for a new code.")
            self._wrong[email] = {**recent, by: [*recent.get(by, ()), now]}

    def _was_right(self, email: str, by: str = "") -> None:
        with self._lock:
            if by:
                self._wrong.get(email, {}).pop(by, None)
            else:
                self._wrong.pop(email, None)

    def _was_wrong(self, store: Any, email: str, by: str, sender: str, with_code: bool) -> None:
        """Keeps the count for every worker, writes the try into "Who changed what", and tells the office when a pause begins."""
        if not store.local_passwords.get(email):
            return  # nobody here, so there is nothing to protect and no institution to tell
        with self.persistence.change(store, self.auth.home_of(email)):
            saved = store.local_passwords.get(email)
            if not saved:
                return
            with self._lock:
                tries = {who: list(times) for who, times in self._wrong.get(email, {}).items()}
            store.local_passwords[email] = {**saved, "tries": tries}
            tenant_id = saved["tenant_id"]
            store.audit_trail.insert(0, audit_trail.line(tenant_id, email, "", "SIGN IN REFUSED", {"with": "code" if with_code else "password", "from": sender}, "wrong"))
            of_all = sum(len(times) for who, times in tries.items() if who.startswith("new:"))
            if len(tries.get(by, ())) == TRIES or of_all == TRIES_OF_ALL and by.startswith("new:"):
                store.emit_event(tenant_id, "SIGN_IN_PAUSED", {"who": email, "from": sender, "tries": TRIES if of_all < TRIES_OF_ALL else TRIES_OF_ALL})

    # -- the admin's side -------------------------------------------------
    def make_code(self, store: Any, tenant_id: str, member: Dict[str, Any], by: str) -> Dict[str, Any]:
        """A code for one person on the list. It is shown once. Their old password works until they use it."""
        if not self.on:
            raise ValueError("Passwords are not used on this server. People sign in with Google.")
        email = member["email"].strip().lower()
        code = "-".join(secrets.token_hex(2) for _ in range(4))
        until = (utc_now() + timedelta(days=CODE_DAYS)).isoformat()
        saved = {k: v for k, v in (store.local_passwords.get(email) or {}).items() if k != "tries"}
        store.local_passwords[email] = {**saved, "tenant_id": tenant_id, "email": email, "code": hashed(code), "code_until": until, "code_by": by, "code_for": member["member_id"]}
        self._was_right(email)  # whoever is waiting because of wrong tries can go on
        return {"email": email, "code": code, "valid_until": until}

    # -- signing in -------------------------------------------------------
    def sign_in(self, store: Any, email: str, password: str, code: str = "", sender: str = "", cookie: str = "") -> Tuple[Dict[str, Any], str]:
        """The account, and what happened. With a code the password becomes the new one. `cookie`: what known_browser() gave this browser."""
        if not self.on:
            raise AuthError("Passwords are not used on this server.")
        begun = time.monotonic()
        email = email.strip().lower()
        by = self._from(email, sender, cookie)
        try:
            self.persistence.refresh(store)  # this address opens no change of its own, and another worker may have made the code
            self._check_tries(email, by, bool(code), store.local_passwords.get(email) or {})
            return self._sign_in(store, email, password, code, by)
        except AuthError as exc:
            if not isinstance(exc, PausedError):
                self._was_wrong(store, email, by, sender, bool(code))
            time.sleep(max(0.0, A_REFUSAL_TAKES - (time.monotonic() - begun)))
            raise

    def _sign_in(self, store: Any, email: str, password: str, code: str, by: str) -> Tuple[Dict[str, Any], str]:
        saved = store.local_passwords.get(email) or {}
        first = False
        if code:
            first = self._check_code(store, email, code, saved)
            check_password(password, email)
            new = hashed(password)
        else:
            self._check_saved(email, password, saved)
            new = ""
        for _ in range(3):
            home = self.auth.home_of(email)
            # Of all the people who could use the first admin's code, only one gets in with it, so their turns are held together.
            homes = {home, *(self.auth.home_of(e) for e in self.auth.admin_emails)} if first else {home}
            with self.persistence.change(store, *sorted(homes)):
                if self.auth.home_of(email) != home or _without_tries(store.local_passwords.get(email)) != _without_tries(saved):
                    continue
                # Checking a password takes a moment, and in it somebody may have been removed or invited anew.
                if not new and not self._is_theirs(email, saved):
                    raise AuthError(WRONG)
                if new and not (self._first_code_works(store, email) if first else self._code_is_for(home, email, saved)):
                    raise AuthError(WRONG_CODE)
                user = self._let_in(store, email, home, new)
                self._was_right(email, "" if new else by)
                known = store.local_passwords.get(email) or {}
                if by in (known.get("tries") or {}):
                    store.local_passwords[email] = {**known, "tries": {who: times for who, times in known["tries"].items() if who != by}}
                return user, "password chosen" if new else "signed in"
        raise AuthError("Your account is being changed. Please try again in a moment.")

    def _check_code(self, store: Any, email: str, code: str, saved: Dict[str, Any]) -> bool:
        """Raises if the code is not right. Returns whether it is the one of the first admin."""
        code = code.strip().lower()
        if matches(code, saved.get("code") or NOBODY) and parse_iso(saved["code_until"]) > utc_now() and self._code_is_for(self.auth.home_of(email), email, saved):
            return False
        if len(self.first_code) >= 12 and secrets.compare_digest(code.encode(), self.first_code.lower().encode()) and self._first_code_works(store, email):
            return True
        raise AuthError(WRONG_CODE)

    def _first_code_works(self, store: Any, email: str) -> bool:
        return email in self.auth.admin_emails and not any((store.local_passwords.get(e) or {}).get("password") for e in self.auth.admin_emails)

    def _code_is_for(self, home: str, email: str, saved: Dict[str, Any]) -> bool:
        """Whether the entry on the list of people for which the code was made is still there."""
        return saved.get("tenant_id") == home and any(m["member_id"] == saved.get("code_for") and m["email"].lower() == email for m in self.governance.members(home))

    def _is_theirs(self, email: str, saved: Dict[str, Any]) -> bool:
        user = self.persistence.get_user(email)
        return bool(user and user["account_id"] == saved.get("account_id"))

    def _check_saved(self, email: str, password: str, saved: Dict[str, Any]) -> None:
        good = matches(password, saved.get("password") or NOBODY)
        if not good or not self._is_theirs(email, saved):
            raise AuthError(WRONG)

    def _let_in(self, store: Any, email: str, home: str, new: str) -> Dict[str, Any]:
        known = self.persistence.get_user(email) or {}
        listed = next((m.get("display_name") for m in self.governance.members(home) if m["email"].lower() == email), "")
        user = self.auth.upsert_login_user({"email": email, "name": known.get("name") or listed, "picture": known.get("picture", ""), "provider": "password"})
        if new:
            user["account_id"] = secrets.token_hex(8)  # ends every session that is still open
            self.persistence.upsert_user(user)
            store.local_passwords[email] = {"tenant_id": user["tenant_id"], "email": email, "password": new, "account_id": user["account_id"], "changed_at": iso_now()}
        store.emit_event(user["tenant_id"], "USER_SSO_LOGIN", {"role": user["role"], "provider": "password"})
        store.audit_trail.insert(0, audit_trail.line(user["tenant_id"], email, user["role"], "SIGN IN", {"with": "a new password" if new else "password"}, "done"))
        return user
