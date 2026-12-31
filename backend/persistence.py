"""
Saving and loading. The database rows are the truth; the store in memory is only a copy of them.

How a change is made, by a request or a job (class Work):
  1. Wait for the institution's turn: one change at a time per institution, across all workers.
  2. Read what others changed since the last look (refresh). Only changed rows are read.
  3. Run the code on private copies (backend.layout.Working). Nobody else sees them.
  4. Compare the copies with the shared data and write only the rows that differ, in one transaction.
  5. Read those rows back like everyone else does. Shared memory never changes in any other way, so a
     change that could not be saved leaves nothing behind.

Reads skip step 1. Every row carries `seq`, a counter kept per institution. It is raised while holding
the institution's turn, so the numbers become visible in order and none is ever missed.
"""

from __future__ import annotations

import contextlib
import itertools
import json
import logging
import os
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Dict, Iterable, Iterator, List, Optional, Set, Tuple
from weakref import WeakKeyDictionary

from backend import audit_trail, occupancy, sealed_records
from backend.core import campus_timezone
from backend.database import (
    LOCK_WAIT_SECONDS,
    DatabaseUnavailableError,
    Postgres,
    Session,
    SQLite,
    plain_errors,
    transaction,
)
from backend.layout import (
    COLLECTIONS,
    LOGS,
    NOT_IN_MEMORY,
    ON_DEMAND,
    PARTS,
    Changes,
    Working,
    current_work,
    differences,
    empty_data,
    parts_that_differ,
)
from backend.logging_utils import get_json_logger, log_event
from backend.sealed_records import SEALED, ChangedOutsideError
from backend.tenant_vault import ProtectedDataLockedError, TenantVaultEngine

__all__ = ["ChangedMeanwhile", "DatabaseUnavailableError", "PersistenceManager", "Work"]

logger = get_json_logger("omnispace.storage")

SELECT_KIOSK = (
    "SELECT token_id, tenant_id, space_id, zone_id, token_hash, label, revoked, revoked_reason, expires_at FROM omnispace_kiosk_tokens"
)
USER_COLUMNS = ("email", "sub", "name", "picture", "tenant_id", "role", "provider", "last_login_at", "show_role_publicly", "account_id")
SELECT_USER = f"SELECT {', '.join(USER_COLUMNS)} FROM omnispace_users"  # noqa: S608  # nosec B608
KIOSK_COLUMNS = ("token_id", "tenant_id", "space_id", "zone_id", "token_hash", "label", "revoked", "revoked_reason", "expires_at")

# How much memory all institutions together may take, in MB (LOADED_DATA_MB). Up to that everything is in memory, as it always was. Above it, what is
# large (layout.ON_DEMAND) is there only for the institutions in use, and those that were not used for longest leave first.
LOADED_DATA_MB = float(os.getenv("LOADED_DATA_MB", "").strip() or 100)
MEMORY_PER_SAVED_BYTE = 4.5  # measured with tests/worldwide.py
IN_USE_SECONDS = 1  # whoever was asked for within this time stays, also above the limit. Requests and jobs hold on to theirs anyway
ON_DEMAND_LIST = ", ".join(f"'{name}'" for name in sorted(ON_DEMAND))

RELOAD_AFTER_SECONDS = 24 * 3600  # a copy not refreshed for this long is read again from the start
KEEP_DELETED_DAYS = 7  # longer than RELOAD_AFTER_SECONDS, so every copy hears of a deletion
KEEP_REPLAYS_DAYS = 30  # how long a door tablet may send the same tap again and get the same answer


_HOURS = ("tenant_id", *occupancy.HOURS_COLUMNS)
ADD_TO_HOURS = (
    f"INSERT INTO omnispace_occupancy_hours ({', '.join(_HOURS)}) VALUES ({', '.join('?' * len(_HOURS))}) "  # noqa: S608  # nosec B608
    "ON CONFLICT (tenant_id, day, space_id, hour) DO UPDATE SET "
    + "".join(f"{name} = omnispace_occupancy_hours.{name} + excluded.{name}, " for name in occupancy.SUMS)
    + "most_devices = CASE WHEN excluded.most_devices > omnispace_occupancy_hours.most_devices "
    "THEN excluded.most_devices ELSE omnispace_occupancy_hours.most_devices END"
)


class ChangedMeanwhile(RuntimeError):
    """Someone else changed the same data while this change was being worked out."""

    def __init__(self, institutions: Iterable[str]) -> None:
        super().__init__("Someone else changed this at the same moment. Please try again.")
        self.institutions = sorted(institutions)


class _Copy:
    """How far one store in memory has followed the database."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.seen: Dict[str, int] = {}  # institution -> seq
        self.epochs: Dict[str, int] = {}
        self.loaded = False
        self.began = 0.0  # when the last refresh began
        self.shorten_at: Dict[str, int] = {}
        self.locked: Set[str] = set()  # institutions whose encrypted records could not be opened: read again once they have another key
        self.changed_outside: Set[Tuple[str, str, str]] = set()  # records that somebody else wrote into the database
        self.weight: Dict[str, float] = {}  # institution -> MB in memory for what is loaded on demand, about
        self.resting: Dict[str, Dict[str, int]] = {}  # institutions that are not loaded -> how many records each collection has
        self.used: Dict[str, float] = {}  # institution -> when somebody last asked for it
        self.pinned: Counter[str] = Counter()  # needed by a request or job that is running


class Work:
    """One change: its private copies, the institutions whose turn it holds, and its transaction."""

    def __init__(self, persistence: "PersistenceManager", store: Any, hold: Iterable[str] = (), reading: bool = False, about: Iterable[str] = ()) -> None:
        """`hold`: whose turn it waits for before it begins. `about`: which institutions it will look at, as far as that is known."""
        self.persistence = persistence
        self.store = store
        self.view = None  # once the work is over, the store shows the shared data again
        self.session: Optional[Session] = None
        self.held: Set[str] = set()
        self.pins: Set[str] = set()
        # Slow things to do once this is saved, such as sending a message, so that nobody waits for them.
        # They must also be done if the server stops before: see NotificationDispatcher.send_waiting().
        self.afterwards: List[Callable[[], Any]] = []
        self.touched: Set[str] = set()  # accounts, sessions and door tablets have tables of their own: which of them were changed
        self._turns: List[threading.Lock] = []
        try:
            if hold:
                self._take(hold)
            persistence.refresh(store, self.session)
            base, self.seen, resting = persistence.shared(store)
            self.view = Working(base, reading, resting)
            for tenant in {*hold, *about}:
                self.wake(tenant)
        except BaseException:
            self.abandon()
            raise

    def wake(self, tenant_id: str) -> None:
        """See everything of this institution, whether it was in memory or not. It stays there until this work is over."""
        if self.view is None or tenant_id in self.pins:
            return
        self.pins.add(tenant_id)
        self.persistence.wake(self.store, tenant_id, self.session, pin=True)
        if tenant_id in self.view.resting:
            self.view.add(tenant_id, self.persistence.shared(self.store)[0])

    def _take(self, institutions: Iterable[str]) -> None:
        """Wait for our turn: first within this process, so waiting costs no database connection, then across all."""
        institutions = sorted(set(institutions) - self.held)
        if self.session is None:
            for turn in self.persistence.turns(institutions):
                if not turn.acquire(timeout=LOCK_WAIT_SECONDS):
                    raise DatabaseUnavailableError("Other changes are still being saved. Please try again in a moment.")
                self._turns.append(turn)
            if not self.persistence.room.acquire(timeout=LOCK_WAIT_SECONDS):
                raise DatabaseUnavailableError("Other changes are still being saved. Please try again in a moment.")
            try:
                with plain_errors():
                    self.session = self.persistence.database.open(change=True)
            except BaseException:
                self.persistence.room.release()
                raise
        with plain_errors():
            for tenant in institutions:
                self.session.lock(tenant)
        self.held.update(institutions)

    def finish(self, refused: bool = False, strict: bool = False, note: Optional[Callable[[Changes], Optional[Dict[str, Any]]]] = None) -> None:
        """
        Save what changed. Raises ChangedMeanwhile, with nothing saved, if an institution whose turn we did
        not hold from the start changed under us: any of its records if `strict` (what we read may be
        outdated, such as a room being free), otherwise only the ones we would overwrite.
        `note` gives the line for the list of who changed what, saved together with the change.
        """
        try:
            changes = self.view.changes(refused)
            entry = note(changes) if note else None
            if entry:
                changes.entries.setdefault(entry["tenant_id"], []).append((audit_trail.LOG, entry))
            if refused:
                self._close(commit=False)  # also undoes what was done to accounts on the way
            if changes:
                unchecked = set(changes.rows) - self.held
                self._take(changes.institutions())
                with plain_errors():
                    self._check(changes, unchecked, strict)
                    self.persistence.write(self.session, changes, self.view['organizations'])
            self._close(commit=True)
        except BaseException:
            self.abandon()
            raise
        self.view = None
        if changes:
            with contextlib.suppress(DatabaseUnavailableError):  # it is saved; the next request reads it
                self.persistence.refresh(self.store)
        for task in self.afterwards if not refused else ():
            self.persistence.later.submit(self.persistence.do_later, task)

    def _check(self, changes: Changes, institutions: Set[str], strict: bool) -> None:
        overtaken = set()
        for tenant in sorted(institutions):
            self.session.name_institution(tenant)
            newer = self.session.execute(
                "SELECT collection, record_id FROM omnispace_records WHERE tenant_id = ? AND seq > ? AND collection <> 'audit_head'",
                (tenant, self.seen.get(tenant, 0)),
            ).fetchall()
            mine = {(collection, record_id) for collection, record_id, _ in changes.rows[tenant]}
            if newer and (strict or mine & {tuple(row) for row in newer}):
                overtaken.add(tenant)
        if overtaken:
            raise ChangedMeanwhile(overtaken)

    def abandon(self) -> None:
        """Give up: nothing is saved, and nobody ever sees it."""
        self.view = None
        with contextlib.suppress(Exception):
            self._close(commit=False)

    def _close(self, commit: bool) -> None:
        session, self.session = self.session, None
        try:
            if session is not None:
                try:
                    with plain_errors():
                        self.persistence.database.close(session, commit)
                finally:
                    self.persistence.room.release()
        finally:
            self.held = set()
            pins, self.pins = self.pins, set()
            self.persistence.unpin(self.store, pins)
            while self._turns:
                self._turns.pop().release()


class PersistenceManager:
    """PostgreSQL when DATABASE_URL is set, otherwise one local SQLite file."""

    def __init__(
        self,
        database_url: Optional[str] = None,
        sqlite_path: Optional[str] = None,
        *,
        pool_min_size: int = 2,
        pool_max_size: int = 16,
        pool_timeout: float = 10.0,
    ) -> None:
        url = (database_url if database_url is not None else os.getenv("DATABASE_URL", "")).strip()
        default_sqlite = Path(__file__).resolve().parent.parent / "data" / "omnispace_local.db"
        self.sqlite_path = Path(sqlite_path or os.getenv("OMNISPACE_SQLITE_PATH", "").strip() or default_sqlite)
        self.database: Any = (
            Postgres(url, int(pool_min_size), int(pool_max_size), float(pool_timeout)) if url else SQLite(self.sqlite_path)
        )
        self.backend = self.database.name
        with plain_errors():
            self.database.create_tables()
        self.rls_role_audit: Dict[str, Any] = self.database.role_check()
        self._copies: "WeakKeyDictionary[Any, _Copy]" = WeakKeyDictionary()
        self._all_turns: Dict[str, threading.Lock] = defaultdict(threading.Lock)
        self._guard = threading.Lock()
        # A change keeps its connection until it is saved. Half of them stay free for everything else.
        self.room = threading.BoundedSemaphore(max(1, int(pool_max_size) // 2))
        self.later = ThreadPoolExecutor(max_workers=4, thread_name_prefix="after-saving")

    # ------------------------------------------------------------------
    # The store: reading
    # ------------------------------------------------------------------
    def _copy_of(self, store: Any) -> _Copy:
        store.persistence = self  # where it finds what is not kept in memory
        with self._guard:
            return self._copies.setdefault(store, _Copy())

    def shared(self, store: Any) -> Tuple[Dict[str, Any], Dict[str, int], Set[str]]:
        """The shared data, how far it has followed each institution, and which of them are not loaded."""
        copy = self._copy_of(store)
        with copy.lock:
            return store.shared_data, dict(copy.seen), set(copy.resting)

    # ------------------------------------------------------------------
    # Institutions that nobody uses now are not kept in memory, once all together are too much for it
    # ------------------------------------------------------------------
    def wake(self, store: Any, tenant_id: str, session: Optional[Session] = None, pin: bool = False) -> None:
        """Have everything of this institution in memory."""
        copy = self._copy_of(store)
        copy.used[tenant_id] = time.monotonic()
        if pin:
            with self._guard:
                copy.pinned[tenant_id] += 1
        if tenant_id not in copy.resting:
            return
        with contextlib.nullcontext(session) if session else transaction(self.database) as db, copy.lock:
            if tenant_id not in copy.resting:
                return  # somebody else has just loaded it
            with plain_errors():
                db.name_institution(tenant_id)
                found = db.execute(
                    f"SELECT collection, record_id, body FROM omnispace_records WHERE tenant_id = ? AND body IS NOT NULL AND collection IN ({ON_DEMAND_LIST}) ORDER BY id",  # noqa: S608  # nosec B608
                    (tenant_id,)).fetchall()
                copy.weight[tenant_id] = self._weigh(db, tenant_id)[0]
                db.name_institution("")
            rows: Dict[str, List[Any]] = defaultdict(list)
            for name, record_id, body in found:
                rows[name].append((tenant_id, record_id, db.loads(body)))
            data = dict(store.shared_data)
            self._unseal(copy, rows, data["tenant_vaults"])
            for name, changed in rows.items():
                data[name] = COLLECTIONS[name].apply(data[name], changed)
            store.shared_data = data
            del copy.resting[tenant_id]
            self._make_room(store, copy, db, tenant_id)

    def unpin(self, store: Any, tenants: Iterable[str]) -> None:
        if tenants:
            copy = self._copy_of(store)
            with self._guard:
                copy.pinned.subtract(tenants)

    def resting(self, store: Any) -> Dict[str, Dict[str, int]]:
        """The institutions that are not in memory, with how many records each collection has."""
        return self._copy_of(store).resting

    def _weigh(self, db: Session, tenant: str) -> Tuple[float, Dict[str, int]]:
        """About how many MB an institution takes in memory, and how many records there are. The session has named it."""
        size = "pg_column_size(body)" if self.backend != SQLite.name else "length(body)"
        found = db.execute(
            f"SELECT collection, SUM(CASE WHEN COALESCE(body ->> 'status', '') IN ('DELETED', 'ARCHIVED') THEN 0 ELSE 1 END), SUM({size}) FROM omnispace_records WHERE tenant_id = ? AND body IS NOT NULL AND collection IN ({ON_DEMAND_LIST}) GROUP BY collection",  # noqa: S608  # nosec B608
            (tenant,)).fetchall()
        return sum(int(size) for _, _, size in found) * MEMORY_PER_SAVED_BYTE / 2**20, {name: int(count) for name, count, _ in found}

    def _make_room(self, store: Any, copy: _Copy, db: Session, just_loaded: str) -> None:
        """Let go of what nobody uses, longest unused first. A request that is still reading it keeps its own view of it."""
        total = sum(copy.weight.values())
        if total <= LOADED_DATA_MB:
            return
        now, going = time.monotonic(), {}
        for tenant in sorted(copy.weight, key=lambda t: copy.used.get(t, 0.0)):
            if total <= LOADED_DATA_MB:
                break
            if tenant == just_loaded or copy.pinned[tenant] > 0 or now - copy.used.get(tenant, -IN_USE_SECONDS) < IN_USE_SECONDS or not copy.weight[tenant]:
                continue
            with plain_errors():
                db.name_institution(tenant)
                going[tenant] = self._weigh(db, tenant)[1]
            total -= copy.weight.pop(tenant)
        if going:
            with plain_errors():
                db.name_institution("")
            store.shared_data = {**store.shared_data, **{name: COLLECTIONS[name].without(store.shared_data[name], going) for name in ON_DEMAND}}
            copy.resting = {**copy.resting, **going}

    def refresh(self, store: Any, session: Optional[Session] = None) -> None:
        """Bring the shared data up to date with what any worker has saved."""
        asked = time.monotonic()
        copy = self._copy_of(store)
        # The connection first, then the lock: whoever holds the lock must never have to wait for a connection.
        with contextlib.nullcontext(session) if session else transaction(self.database) as db, copy.lock:
            if session is None and copy.began > asked:
                return  # another refresh began after we asked, and has already finished
            began = time.monotonic()
            events = self._read_changes(store, copy, db)
            copy.began = began
        for event in events:
            store.tell_listeners(event)

    def _read_changes(self, store: Any, copy: _Copy, db: Session, everything: bool = False) -> List[Dict[str, Any]]:
        rows: Dict[str, List[Any]] = defaultdict(list)
        entries: Dict[str, List[Any]] = defaultdict(list)
        with plain_errors():
            versions = {tenant: (seq, epoch) for tenant, seq, epoch in db.execute("SELECT tenant_id, seq, epoch FROM omnispace_versions")}
            if not versions:
                return []  # nothing was ever saved: keep the sample data the store was made with
            was_replaced = any(versions.get(tenant, (0, -1))[1] != epoch for tenant, epoch in copy.epochs.items())
            starting = not copy.loaded or was_replaced or time.monotonic() - copy.began > RELOAD_AFTER_SECONDS
            data, seen = (empty_data(), {}) if starting else (dict(store.shared_data), dict(copy.seen))
            behind = [tenant for tenant, (seq, _) in versions.items() if seq > seen.get(tenant, 0)]
            resting, weight = ({}, {}) if starting else (dict(copy.resting), copy.weight)
            if starting and not everything:
                weights = {}
                for tenant in behind:
                    db.name_institution(tenant)
                    weights[tenant] = self._weigh(db, tenant)
                room = LOADED_DATA_MB if sum(mb for mb, _ in weights.values()) > LOADED_DATA_MB else float("inf")
                for tenant in sorted(weights, key=lambda t: (-copy.pinned[t], -copy.used.get(t, 0.0))):
                    mb, counts = weights[tenant]
                    if mb and room != float("inf") and (mb > room or tenant not in copy.used) and not copy.pinned[tenant]:
                        resting[tenant] = counts
                    else:
                        weight[tenant], room = mb, room - mb
            for tenant in behind:
                since = seen.get(tenant, 0)
                db.name_institution(tenant)
                left_out = f" AND collection NOT IN ({ON_DEMAND_LIST})" if tenant in resting else ""
                if left_out and not starting:
                    resting[tenant] = self._weigh(db, tenant)[1]
                # One statement, so records and logs are from the same moment.
                found = db.execute(
                    f"SELECT id, seq, collection, record_id, body FROM omnispace_records WHERE tenant_id = ? AND seq > ?{left_out} "  # noqa: S608  # nosec B608 - names from above
                    "UNION ALL SELECT id, seq, collection, NULL, body FROM omnispace_logs WHERE tenant_id = ? AND seq > ? AND (? OR collection NOT IN (?, ?))",
                    (tenant, since, tenant, since, everything, *NOT_IN_MEMORY),
                ).fetchall()
                found.sort(key=lambda row: row[0])
                for _, seq, name, record_id, body in found:
                    if name not in PARTS:
                        continue  # written by another version of the app
                    if name in LOGS:
                        entries[name].append(db.loads(body))
                    else:
                        rows[name].append((tenant, record_id, db.loads(body)))
                        if name in ON_DEMAND and since:
                            weight[tenant] = weight.get(tenant, 0.0) + 500 * MEMORY_PER_SAVED_BYTE / 2**20
                    seen[tenant] = max(seen.get(tenant, 0), seq)
                seen[tenant] = max(seen.get(tenant, 0), versions[tenant][0])
            if behind:
                db.name_institution("")
        if starting:
            copy.locked, copy.changed_outside = set(), set()
        has_new_key = {tenant for tenant, _, _ in rows.get("tenant_vaults", ())} & copy.locked
        self._unseal(copy, rows, {**data["tenant_vaults"], **{tenant: vault for tenant, _, vault in rows.get("tenant_vaults", ())}})
        for name, changed in rows.items():
            data[name] = COLLECTIONS[name].apply(data[name], changed)
        for name, added in entries.items():
            data[name] = LOGS[name].apply(data[name], added)
            if len(data[name]) > copy.shorten_at.get(name, LOGS[name].keep):
                data[name] = LOGS[name].shorten(data[name])
                copy.shorten_at[name] = len(data[name]) + max(100, LOGS[name].keep // 10)
        store.shared_data = data
        copy.resting, copy.weight = resting, weight
        copy.seen, copy.epochs = seen, {tenant: epoch for tenant, (_, epoch) in versions.items()}
        copy.loaded = not has_new_key or starting  # what could not be opened before is read again next time
        return [] if starting else entries["event_feed"]

    @staticmethod
    def _unseal(copy: _Copy, rows: Dict[str, List[Any]], vaults: Dict[str, Any]) -> None:
        """Open what is saved encrypted. What cannot be opened is left out and reported by problems(): everything else still works."""
        for name in SEALED & rows.keys():
            opened = []
            for tenant, record_id, body in rows[name]:
                copy.changed_outside.discard((tenant, name, record_id))
                try:
                    opened.append((tenant, record_id, body and sealed_records.unseal(vaults.get(tenant) or {}, name, record_id, body)))
                except ProtectedDataLockedError:
                    copy.locked.add(tenant)
                except ChangedOutsideError:
                    copy.changed_outside.add((tenant, name, record_id))
                    log_event(logger, "record_changed_outside", level=logging.ERROR, institution=tenant, collection=name)
            rows[name] = opened

    # ------------------------------------------------------------------
    # The store: writing
    # ------------------------------------------------------------------
    def turns(self, institutions: Iterable[str]) -> List[threading.Lock]:
        names = institutions if self.backend != SQLite.name else ["the whole file"]
        with self._guard:
            return [self._all_turns[name] for name in names]

    def write(self, session: Session, changes: Changes, organizations: Dict[str, Any], new_epoch: bool = False, as_it_is: bool = False) -> None:
        """
        `organizations` says in which time zone an institution's sensor readings are added up.
        `as_it_is`: these rows come from a backup, so what is encrypted in them already is.
        """
        for tenant in changes.institutions():
            session.name_institution(tenant)
            entries, rows = changes.entries.get(tenant, []), list(changes.rows.get(tenant, ()))
            if not as_it_is and any(name in SEALED and content is not None for name, _, content in rows):
                vault = next((content for name, _, content in rows if name == "tenant_vaults" and content), None) or self._vault(session, tenant)
                if not vault:
                    vault = TenantVaultEngine.new_vault(tenant)
                    rows.append(("tenant_vaults", tenant, vault))
                rows = [(name, record_id, self._sealed(vault, name, record_id, content)) for name, record_id, content in rows]
            if any(name == audit_trail.LOG for name, _ in entries):
                sealed, head = audit_trail.chain(session, tenant, [entry for name, entry in entries if name == audit_trail.LOG])
                in_turn = iter(sealed)  # each stays where it was: a backup is compared line by line after it was put back
                entries = [(name, next(in_turn) if name == audit_trail.LOG else entry) for name, entry in entries]
                rows += [(audit_trail.HEAD, "head", head)] if head else []
            seq = session.execute(
                "INSERT INTO omnispace_versions (tenant_id, seq, epoch) VALUES (?, 1, 0) ON CONFLICT (tenant_id) "
                "DO UPDATE SET seq = omnispace_versions.seq + 1, epoch = omnispace_versions.epoch + ? RETURNING seq",
                (tenant, int(new_epoch)),
            ).fetchone()[0]
            session.many(
                "INSERT INTO omnispace_records (tenant_id, collection, record_id, body, seq) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT (tenant_id, collection, record_id) "
                "DO UPDATE SET body = excluded.body, seq = excluded.seq, updated_at = CURRENT_TIMESTAMP",
                [
                    (tenant, name, record_id, None if content is None else json.dumps(content), seq)
                    for name, record_id, content in rows
                ],
            )
            session.many(
                "INSERT INTO omnispace_logs (tenant_id, collection, body, seq) VALUES (?, ?, ?, ?)",
                [(tenant, name, json.dumps(entry), seq) for name, entry in entries],
            )
            readings = [entry for name, entry in entries if name == "occupancy_logs"]
            session.many(
                ADD_TO_HOURS, [(tenant, *row) for row in occupancy.per_hour(readings, campus_timezone(organizations.get(tenant)))],
            )
        session.name_institution("")

    @contextlib.contextmanager
    def change(self, store: Any, *institutions: str) -> Iterator[None]:
        """Change data outside a request (jobs, scripts). Inside a request it just becomes part of that one."""
        if current_work.get() is not None:
            yield
            return
        work = Work(self, store, hold=institutions)
        token = current_work.set(work)
        try:
            yield
        except BaseException:
            work.abandon()
            raise
        else:
            work.finish()
        finally:
            current_work.reset(token)

    @contextlib.contextmanager
    def looking(self, store: Any, tenant_id: str) -> Iterator[None]:
        """For a job that only reads: the institution is in memory, and stays there until the job is through with it."""
        if current_work.get() is not None:
            store.wake(tenant_id)
            yield
            return
        work = Work(self, store, reading=True, about=[tenant_id])
        token = current_work.set(work)
        try:
            yield
        finally:
            current_work.reset(token)
            work.abandon()

    @staticmethod
    def do_later(task: Callable[[], Any]) -> None:
        try:
            task()
        except Exception as exc:
            log_event(logger, "task_after_saving_failed", level=logging.ERROR, error=str(exc))

    # ------------------------------------------------------------------
    # What is saved encrypted: backend/sealed_records.py
    # ------------------------------------------------------------------
    @staticmethod
    def _vault(session: Session, tenant: str) -> Optional[Dict[str, Any]]:
        """The keys of the institution that the session has named."""
        row = session.execute(
            "SELECT body FROM omnispace_records WHERE tenant_id = ? AND collection = 'tenant_vaults' AND record_id = ?", (tenant, tenant)).fetchone()
        return session.loads(row[0]) if row else None

    @staticmethod
    def _sealed(vault: Dict[str, Any], name: str, record_id: str, content: Any) -> Any:
        if name not in SEALED or content is None or sealed_records.is_sealed(content) or not sealed_records.can_seal(vault):
            return content
        return sealed_records.seal(vault, name, record_id, content)

    def seal_old_records(self) -> int:
        """
        Encrypt what was saved before December 2026, at every start and after a backup was put back. In steps, so that others
        get their turn. Returns how many there were. What the records say stays the same, so nobody has to read them again.
        """
        done, step = 0, 1000
        with transaction(self.database) as session:
            tenants = [row[0] for row in session.execute("SELECT tenant_id FROM omnispace_versions").fetchall()]
        for tenant in tenants:
            for table in ("omnispace_records", "omnispace_archive"):
                changed = step
                while changed == step:
                    with transaction(self.database, change=True) as session:
                        session.lock(tenant)
                        session.name_institution(tenant)
                        changed = self._seal_some(session, tenant, table, step)
                    done += changed
        if done:
            with plain_errors():
                self.database.forget_deleted()
        return done

    def _seal_some(self, session: Session, tenant: str, table: str, step: int) -> int:
        plain = session.execute(
            f"SELECT collection, record_id, body FROM {table} WHERE tenant_id = ? AND collection IN ({', '.join('?' * len(SEALED))}) "  # noqa: S608  # nosec B608 - names from above
            "AND body IS NOT NULL AND CAST(body AS TEXT) NOT LIKE ? LIMIT ?", (tenant, *sorted(SEALED), sealed_records.BEGINS, step)).fetchall()
        if not plain:
            return 0
        vault = self._vault(session, tenant)
        if not vault:
            vault = TenantVaultEngine.new_vault(tenant)
            self.write(session, Changes.of(tenant, [("tenant_vaults", tenant, vault)]), {})
            session.name_institution(tenant)
        try:
            sealed = [
                (json.dumps(sealed_records.seal(vault, name, record_id, session.loads(body))), tenant, name, record_id) for name, record_id, body in plain]
        except ProtectedDataLockedError:
            return 0  # the readiness page already asks the operator to unlock it
        session.many(f"UPDATE {table} SET body = ? WHERE tenant_id = ? AND collection = ? AND record_id = ?", sealed)  # noqa: S608  # nosec B608
        return len(sealed)

    # ------------------------------------------------------------------
    # The store: first start, reset, and moving the old single text
    # ------------------------------------------------------------------
    def start(self, store: Any) -> Work:
        """
        Load the data at start-up. The very first start saves the sample data the store was made with.
        Workers starting together take turns until finish() is called on the result, which saves what
        the engines added while they were built.
        """
        self._first_rows(store, sample_data=True)
        return Work(self, store, hold=["start"])

    def load_store(self, store: Any) -> bool:
        """Fill the store from the database. False if nothing was ever saved there."""
        self._first_rows(store, sample_data=False)
        self.refresh(store)
        return self._copy_of(store).loaded

    def save_store(self, store: Any) -> None:
        """Replace everything in the database with this store."""
        with transaction(self.database, change=True) as session:
            session.lock("start")
            store.shared_data = self.replace_all(session, store.shared_data)
            versions = session.execute("SELECT tenant_id, seq, epoch FROM omnispace_versions").fetchall()
        store.shared_data = {**store.shared_data, **{name: LOGS[name].empty() for name in NOT_IN_MEMORY}}
        copy = self._copy_of(store)
        with copy.lock:
            copy.seen = {tenant: seq for tenant, seq, _ in versions}
            copy.epochs = {tenant: epoch for tenant, _, epoch in versions}
            copy.loaded, copy.began = True, time.monotonic()

    def reset_store(self, store: Any) -> None:
        store.__init__()
        self.save_store(store)

    def replace_all(self, session: Session, data: Dict[str, Any]) -> Dict[str, Any]:
        """Returns the data as it is saved: with a key for every institution that needs one."""
        data = sealed_records.with_vaults(data)
        changes = differences(empty_data(), data)
        for (tenant,) in session.execute("SELECT tenant_id FROM omnispace_versions").fetchall():
            changes.rows.setdefault(tenant, [])  # also tells every worker about institutions that are gone
        for tenant in changes.institutions():
            session.lock(tenant)
            self.delete_rows(session, tenant)
        self.write(session, changes, data["organizations"], new_epoch=True)
        return data

    @staticmethod
    def delete_rows(session: Session, tenant_id: str) -> None:
        session.name_institution(tenant_id)
        for table in ("omnispace_records", "omnispace_logs", "omnispace_occupancy_hours", "omnispace_archive", "omnispace_files"):
            session.execute(f"DELETE FROM {table} WHERE tenant_id = ?", (tenant_id,))  # noqa: S608  # nosec B608 - names from above

    def _first_rows(self, store: Any, sample_data: bool) -> None:
        """
        Until December 2026 everything was saved as one text. If there are no rows yet, move that text
        into rows, once, in one transaction. The text itself stays as it is, as a safety copy.
        """
        with transaction(self.database, change=True) as session:
            session.lock("start")  # of several workers starting together, only one does this
            if session.execute("SELECT 1 FROM omnispace_versions LIMIT 1").fetchone():
                return
            text = session.execute("SELECT payload FROM omnispace_state_store WHERE state_key = 'primary_snapshot'").fetchone()
            if text:
                old = session.loads(text[0])
                data = {name: old.get(name, content) for name, content in store.shared_data.items()}
                self._check_moved(session, self.replace_all(session, data))
            elif sample_data:
                self.replace_all(session, store.shared_data)

    def _check_moved(self, session: Session, data: Dict[str, Any]) -> None:
        moved = SimpleNamespace(shared_data=empty_data())
        self._read_changes(moved, _Copy(), session, everything=True)
        different = parts_that_differ(data, moved.shared_data)
        if different:
            raise RuntimeError(f"The saved data could not be moved to the new format without loss ({', '.join(different)}). Nothing was changed.")

    # ------------------------------------------------------------------
    # Housekeeping, once a day
    # ------------------------------------------------------------------
    @staticmethod
    def _tidy_by_age(session: Session, tenant: str, name: str, keep: int, limit: str) -> int:
        """Remove entries written before `limit`, but never one of the newest `keep`. The list of who changed what only if it is whole there."""
        newest = session.execute(
            "SELECT id FROM omnispace_logs WHERE tenant_id = ? AND collection = ? ORDER BY id DESC LIMIT 1 OFFSET ?", (tenant, name, keep)).fetchone()
        last_old = 0
        while newest:
            rows = session.execute(
                "SELECT id, body FROM omnispace_logs WHERE tenant_id = ? AND collection = ? AND id > ? AND id <= ? ORDER BY id LIMIT 1000",
                (tenant, name, last_old, newest[0])).fetchall()
            old = [entry_id for entry_id, body in rows if str(session.loads(body).get("timestamp", "")) < limit]
            last_old = old[-1] if old else last_old
            if len(old) < 1000:
                break
        if not last_old or name == audit_trail.LOG and not audit_trail.may_go(session, tenant, last_old):
            return 0
        return session.execute("DELETE FROM omnispace_logs WHERE tenant_id = ? AND collection = ? AND id <= ?", (tenant, name, last_old)).rowcount

    def tidy(self, store: Any) -> Dict[str, int]:
        """Remove what is past its time: old log entries, deletion marks, sign-outs and tablet replays."""
        now = datetime.now(timezone.utc)
        replays_before = (now - timedelta(days=KEEP_REPLAYS_DAYS)).isoformat()
        removed = 0
        with transaction(self.database) as session:
            session.execute("DELETE FROM omnispace_revoked_tokens WHERE exp < ?", (int(now.timestamp()),))
            session.execute("DELETE FROM omnispace_idempotency_keys WHERE created_at < ?", (replays_before,))
            session.execute("DELETE FROM omnispace_request_counts WHERE slot < ?", (int(now.timestamp()) // 10 - 60,))  # of workers that are gone
            tenants = [row[0] for row in session.execute("SELECT tenant_id FROM omnispace_versions").fetchall()]
        for tenant in tenants:
            with transaction(self.database, change=True) as session:
                session.lock(tenant)  # nobody may add to the list of who changed what while its beginning is moved
                session.name_institution(tenant)
                for name, log in LOGS.items():
                    if log.days:
                        removed += self._tidy_by_age(session, tenant, name, log.keep, (now - timedelta(days=log.days)).isoformat())
                        continue
                    removed += session.execute(
                        "DELETE FROM omnispace_logs WHERE tenant_id = ? AND collection = ? AND id <= ("
                        "SELECT id FROM omnispace_logs WHERE tenant_id = ? AND collection = ? ORDER BY id DESC LIMIT 1 OFFSET ?)",
                        (tenant, name, tenant, name, log.keep),
                    ).rowcount
                session.execute(
                    "DELETE FROM omnispace_records WHERE tenant_id = ? AND body IS NULL AND updated_at < ?",
                    (tenant, (now - timedelta(days=KEEP_DELETED_DAYS)).isoformat()),
                )
                session.execute(
                    "DELETE FROM omnispace_occupancy_hours WHERE tenant_id = ? AND day < ?",
                    (tenant, (now - timedelta(days=occupancy.KEEP_HOURS_DAYS)).date().isoformat()),
                )
            with self.change(store, tenant):
                # The same answers, kept a second time by the kiosk engine. One day in memory is enough.
                taps, a_day_ago = store.kiosk_sync_ids.get(tenant, {}), (now - timedelta(days=1)).isoformat()
                for key in [key for key, tap in taps.items() if tap["synced_at"] < a_day_ago]:
                    del taps[key]
        return {"institutions": len(tenants), "log_entries_removed": removed}

    # ------------------------------------------------------------------
    # What is not kept in memory
    # ------------------------------------------------------------------
    @contextlib.contextmanager
    def transaction_of(self, tenant_id: str) -> Iterator[Session]:
        """One institution's own rows, as part of the change being made if there is one."""
        with self._db() as db:
            db.name_institution(tenant_id)
            yield db
            db.name_institution("")

    def usual_day(self, tenant_id: str, since_day: str) -> List[Tuple[Any, ...]]:
        with self.transaction_of(tenant_id) as db:
            rows = db.execute(occupancy.USUAL_DAY, (tenant_id, since_day)).fetchall()
        return [(space_id, hour, days, empty, round(float(devices), 2)) for space_id, hour, days, empty, devices in rows]

    def booked_and_empty(self, tenant_id: str, since_day: str) -> List[Tuple[str, int, int]]:
        with self.transaction_of(tenant_id) as db:
            rows = db.execute(occupancy.BOOKED_AND_EMPTY, (tenant_id, since_day)).fetchall()
        return [(str(day), int(booked), int(empty)) for day, booked, empty in rows]

    def add_to_archive(self, tenant_id: str, rows: List[Tuple[str, str, str, str]]) -> None:
        """(collection, record id, content, over since). See backend/archive.py."""
        with self.transaction_of(tenant_id) as db:
            if any(name in SEALED for name, *_ in rows):
                # Without a key there was nothing to encrypt it with when it was saved either: seal_old_records() makes one.
                vault = self._vault(db, tenant_id) or {}
                rows = [
                    (name, record_id, json.dumps(self._sealed(vault, name, record_id, json.loads(text))) if name in SEALED else text, over_since)
                    for name, record_id, text, over_since in rows]
            db.many(
                "INSERT INTO omnispace_archive (tenant_id, collection, record_id, body, over_since) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT (tenant_id, collection, record_id) DO UPDATE SET body = excluded.body, over_since = excluded.over_since",
                [(tenant_id, *row) for row in rows],
            )

    def delete_from_archive(self, tenant_id: str, name: str, over_before: str) -> None:
        with self.transaction_of(tenant_id) as db:
            db.execute("DELETE FROM omnispace_archive WHERE tenant_id = ? AND collection = ? AND over_since < ?", (tenant_id, name, over_before))

    # -- about one group of students (backend/attendance.py). Its id is part of every record about it.
    def delete_from_archive_about(self, tenant_id: str, name: str, text: str = "") -> None:
        where, params = self._archive_where(tenant_id, name, text)
        with self.transaction_of(tenant_id) as db:
            db.execute(f"DELETE FROM omnispace_archive WHERE {where}", params)  # noqa: S608  # nosec B608 - built below

    def archived_about(self, tenant_id: str, name: str, text: str, begin: datetime, end: datetime) -> List[Dict[str, Any]]:
        """Everything that was over between two moments."""
        where, params = self._archive_where(tenant_id, name, text)
        times = [moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") for moment in (begin, end)]
        with self.transaction_of(tenant_id) as db:
            rows = db.execute(
                f"SELECT record_id, body FROM omnispace_archive WHERE {where} AND over_since >= ? AND over_since < ?", [*params, *times]).fetchall()  # noqa: S608  # nosec B608
            return self._opened(db, tenant_id, name, rows)

    def _opened(self, db: Session, tenant_id: str, name: str, rows: Iterable[Tuple[str, Any]]) -> List[Dict[str, Any]]:
        """The content of rows of the archive, given as (record id, body)."""
        if name not in SEALED:
            return [db.loads(body) for _, body in rows]
        vault = self._vault(db, tenant_id) or {}
        return [sealed_records.unseal(vault, name, record_id, db.loads(body)) for record_id, body in rows]

    def change_archive(self, tenant_id: str, name: str, text: str, change: Callable[[Dict[str, Any]], bool]) -> None:
        """Let `change` correct each record; it says whether it did."""
        after, page = ("", ""), 500
        while True:
            rows = self.read_archive(tenant_id, name, text, after, page)
            self.add_to_archive(tenant_id, [
                (name, record_id, json.dumps(record, ensure_ascii=False), over_since) for over_since, record_id, record in rows if change(record)])
            if len(rows) < page:
                return
            after = rows[-1][:2]

    @staticmethod
    def _archive_where(tenant_id: str, name: str, search: str) -> Tuple[str, List[Any]]:
        where, params = "tenant_id = ? AND collection = ?", [tenant_id, name]
        if search:
            for special in "\\%_":
                search = search.replace(special, f"\\{special}")
            text = "record_id" if name in SEALED else "CAST(body AS TEXT)"  # an encrypted text cannot be searched, but its group is in the id
            where, params = f"{where} AND LOWER({text}) LIKE ? ESCAPE '\\'", [*params, f"%{search.lower()}%"]
        return where, params

    def read_archive(self, tenant_id: str, name: str, search: str, after: Tuple[str, str], limit: int) -> List[Tuple[str, str, Any]]:
        """Newest first, from just after the record `after` (over since, record id) on."""
        if search and name == "gatepasses":
            return list(itertools.islice(self._search_archive(tenant_id, name, search, after), limit))
        where, params = self._archive_where(tenant_id, name, search)
        if after[0]:
            where, params = f"{where} AND (over_since, record_id) < (?, ?)", [*params, *after]
        with self.transaction_of(tenant_id) as db:
            rows = db.execute(
                f"SELECT over_since, record_id, body FROM omnispace_archive WHERE {where} "  # noqa: S608  # nosec B608 - built above
                "ORDER BY over_since DESC, record_id DESC LIMIT ?", [*params, limit],
            ).fetchall()
            opened = self._opened(db, tenant_id, name, [(record_id, body) for _, record_id, body in rows])
            return [(over_since, record_id, record) for (over_since, record_id, _), record in zip(rows, opened, strict=True)]

    def _search_archive(self, tenant_id: str, name: str, search: str, after: Tuple[str, str] = ("", "")) -> Iterator[Tuple[str, str, Any]]:
        """The database cannot look into what is encrypted, so it is opened and searched here."""
        page = 1000
        while True:
            rows = self.read_archive(tenant_id, name, "", after, page)
            yield from (row for row in rows if search.lower() in json.dumps(row[2], ensure_ascii=False).lower())
            if len(rows) < page:
                return
            after = rows[-1][:2]

    def count_archive(self, tenant_id: str, name: str, search: str) -> int:
        if search and name == "gatepasses":
            return sum(1 for _ in self._search_archive(tenant_id, name, search))
        where, params = self._archive_where(tenant_id, name, search)
        with self.transaction_of(tenant_id) as db:
            return db.execute(f"SELECT COUNT(*) FROM omnispace_archive WHERE {where}", params).fetchone()[0]  # noqa: S608  # nosec B608

    # ------------------------------------------------------------------
    # Accounts, tokens and leases: tables of their own, always read from the database
    # ------------------------------------------------------------------
    @contextlib.contextmanager
    def _db(self) -> Iterator[Session]:
        """The transaction of the change being made, so accounts and data are saved together. Otherwise a new one."""
        work = current_work.get()
        if work is not None and work.persistence is self and work.session is not None:
            with plain_errors():
                yield work.session
        else:
            with transaction(self.database) as session:
                yield session

    @contextlib.contextmanager
    def steady_view(self) -> Iterator[Session]:
        """For reading a lot: everything in it is from the same moment, whatever is saved meanwhile."""
        with transaction(self.database) as session:
            if session.is_postgres:
                session.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            yield session

    @staticmethod
    def _touch(what: str) -> None:
        """For the list of who changed what."""
        work = current_work.get()
        if work is not None:
            work.touched.add(what)

    def _one(self, sql: str, params: Iterable[Any]) -> Any:
        with self._db() as db:
            return db.execute(sql, tuple(params)).fetchone()

    def _run(self, sql: str, params: Iterable[Any] = ()) -> None:
        with self._db() as db:
            db.execute(sql, tuple(params))

    @staticmethod
    def _user(row: Any) -> Dict[str, Any]:
        user = dict(zip(USER_COLUMNS, row, strict=True))
        return {**user, "show_role_publicly": bool(user["show_role_publicly"])}

    def upsert_user(self, user: Dict[str, Any]) -> None:
        self._run(
            f"INSERT INTO omnispace_users ({', '.join(USER_COLUMNS)}) "  # noqa: S608  # nosec B608
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (email) DO UPDATE SET sub = excluded.sub, name = excluded.name, "
            "picture = excluded.picture, tenant_id = excluded.tenant_id, role = excluded.role, provider = excluded.provider, "
            "last_login_at = excluded.last_login_at, show_role_publicly = excluded.show_role_publicly, account_id = excluded.account_id",
            (
                user["email"].strip().lower(), user["sub"], user["name"], user.get("picture", ""),
                user.get("tenant_id", "horizon-univ"), user.get("role", "STANDARD_USER"),
                user.get("provider", "google_oidc"), user["last_login_at"], bool(user.get("show_role_publicly", True)),
                user.get("account_id", ""),
            ),
        )

    def get_user(self, email: str) -> Optional[Dict[str, Any]]:
        row = self._one(f"{SELECT_USER} WHERE email = ?", (email.strip().lower(),))
        return self._user(row) if row else None

    def has_users(self, tenant_id: str) -> bool:
        return self._one("SELECT 1 FROM omnispace_users WHERE tenant_id = ? LIMIT 1", (tenant_id,)) is not None

    def list_users(self, tenant_id: Optional[str] = None) -> List[Dict[str, Any]]:
        where, params = ("WHERE tenant_id = ?", (tenant_id,)) if tenant_id else ("", ())
        with self._db() as db:
            rows = db.execute(f"{SELECT_USER} {where} ORDER BY last_login_at DESC", params).fetchall()
        return [self._user(row) for row in rows]

    def update_user_role(self, email: str, role: str, tenant_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        self._touch("accounts")
        self._run("UPDATE omnispace_users SET role = ?, tenant_id = COALESCE(?, tenant_id) WHERE email = ?", (role, tenant_id, email.strip().lower()))
        return self.get_user(email)

    def update_user_visibility(self, email: str, show_role_publicly: bool) -> Optional[Dict[str, Any]]:
        self._touch("accounts")
        self._run("UPDATE omnispace_users SET show_role_publicly = ? WHERE email = ?", (bool(show_role_publicly), email.strip().lower()))
        return self.get_user(email)

    def delete_user(self, email: str) -> None:
        """End a person's access. Their sessions stop working at their next request."""
        self._touch("accounts")
        self._run("DELETE FROM omnispace_users WHERE email = ?", (email.strip().lower(),))

    # -- signed-out sessions -------------------------------------------
    def revoke_token(self, jti: str, exp: int, reason: str = "logout") -> bool:
        """False if it was ended before. Of several asking at the same moment, exactly one hears True."""
        if reason != "rotated":  # every open screen does that every now and then
            self._touch("sessions")
        with self._db() as db:
            return db.execute(
                "INSERT INTO omnispace_revoked_tokens (jti, exp, reason) VALUES (?, ?, ?) ON CONFLICT (jti) DO NOTHING", (jti, int(exp), reason)
            ).rowcount > 0

    def is_token_revoked(self, jti: str) -> bool:
        return bool(jti) and self._one("SELECT 1 FROM omnispace_revoked_tokens WHERE jti = ?", (jti,)) is not None

    # -- the platform owner's role switch ------------------------------
    def get_role_switch_enabled(self, email: str) -> bool:
        row = self._one("SELECT enabled FROM omnispace_role_switch_state WHERE email = ?", (str(email or "").strip().lower(),))
        return bool(row and row[0])

    def set_role_switch_enabled(self, email: str, enabled: bool) -> None:
        self._touch("role_switch")
        self._run(
            "INSERT INTO omnispace_role_switch_state (email, enabled) VALUES (?, ?) "
            "ON CONFLICT (email) DO UPDATE SET enabled = excluded.enabled, updated_at = CURRENT_TIMESTAMP",
            (str(email or "").strip().lower(), bool(enabled)),
        )

    def clear_role_switch_state(self) -> None:
        self._run("DELETE FROM omnispace_role_switch_state")

    # -- door tablets --------------------------------------------------
    @staticmethod
    def _kiosk(row: Any) -> Dict[str, Any]:
        token = dict(zip(KIOSK_COLUMNS, row, strict=True))
        expires = token["expires_at"]
        return {**token, "revoked": bool(token["revoked"]), "expires_at": expires if isinstance(expires, str) else expires.isoformat()}

    def store_kiosk_token(self, record: Dict[str, Any]) -> None:
        self._touch("door_tablets")
        self._run(
            "INSERT INTO omnispace_kiosk_tokens (token_id, tenant_id, space_id, zone_id, token_hash, label, revoked, revoked_reason, "
            "expires_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                record["token_id"], record["tenant_id"], record["space_id"], record.get("zone_id", ""), record["token_hash"],
                record.get("label", "Room Kiosk"), bool(record.get("revoked", False)), record.get("revoked_reason", ""),
                record["expires_at"],
            ),
        )

    def get_kiosk_token(self, token_id: str) -> Optional[Dict[str, Any]]:
        row = self._one(f"{SELECT_KIOSK} WHERE token_id = ?", (token_id or "",))
        return self._kiosk(row) if row else None

    def revoke_kiosk_token(self, token_id: str, reason: str = "manual_revoke") -> bool:
        self._touch("door_tablets")
        with self._db() as db:
            return db.execute(
                "UPDATE omnispace_kiosk_tokens SET revoked = TRUE, revoked_reason = ? WHERE token_id = ?", (reason, token_id)
            ).rowcount > 0

    def list_kiosk_tokens(self, tenant_id: str) -> List[Dict[str, Any]]:
        with self._db() as db:
            rows = db.execute(f"{SELECT_KIOSK} WHERE tenant_id = ? ORDER BY created_at DESC", (tenant_id,)).fetchall()
        return [{key: value for key, value in self._kiosk(row).items() if key != "token_hash"} for row in rows]

    # -- answers already given to a tap that a tablet may send twice ----
    def get_idempotency_result(self, tenant_id: str, idempotency_key: str) -> Optional[Dict[str, Any]]:
        with self._db() as db:
            row = db.execute(
                "SELECT response_json FROM omnispace_idempotency_keys WHERE tenant_id = ? AND idempotency_key = ?",
                (tenant_id, idempotency_key),
            ).fetchone()
            return db.loads(row[0]) if row else None

    def store_idempotency_result(self, tenant_id: str, idempotency_key: str, response_payload: Dict[str, Any]) -> None:
        if idempotency_key:
            self._run(
                "INSERT INTO omnispace_idempotency_keys (tenant_id, idempotency_key, response_json) VALUES (?, ?, ?) "
                "ON CONFLICT (tenant_id, idempotency_key) DO NOTHING",
                (tenant_id, idempotency_key, json.dumps(response_payload)),
            )

    # -- request limits ------------------------------------------------
    def share_request_counts(self, worker: str, rows: List[Tuple[str, str, int, int]], names: List[str], first_slot: int) -> List[Tuple[str, int, int]]:
        """Save this worker's counts, and read what the other workers counted for the same people: (who, slot, hits)."""
        marks = ", ".join("?" * len(names)) or "''"
        with self._db() as db:
            db.many(
                "INSERT INTO omnispace_request_counts (who, worker, slot, hits) VALUES (?, ?, ?, ?) "
                "ON CONFLICT (who, slot, worker) DO UPDATE SET hits = excluded.hits", sorted(rows),
            )
            db.execute("DELETE FROM omnispace_request_counts WHERE worker = ? AND slot < ?", (worker, first_slot))
            return [tuple(row) for row in db.execute(
                "SELECT who, slot, SUM(hits) FROM omnispace_request_counts "  # noqa: S608  # nosec B608 - only question marks are added
                f"WHERE worker <> ? AND slot >= ? AND who IN ({marks}) GROUP BY who, slot", (worker, first_slot, *names),
            ).fetchall()]

    # -- who runs a background job -------------------------------------
    def try_acquire_scheduler_lease(self, job_name: str, holder_id: str, ttl_seconds: int) -> bool:
        now = datetime.now(timezone.utc)
        row = self._one(
            "INSERT INTO omnispace_scheduler_leases (job_name, holder_id, acquired_at, expires_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT (job_name) DO UPDATE SET holder_id = excluded.holder_id, acquired_at = excluded.acquired_at, "
            "expires_at = excluded.expires_at WHERE omnispace_scheduler_leases.expires_at <= excluded.acquired_at "
            "RETURNING holder_id",
            (job_name, holder_id, now.isoformat(), (now + timedelta(seconds=max(1, int(ttl_seconds)))).isoformat()),
        )
        return row is not None

    def record_scheduler_run(self, job_name: str, status: str = "ok", retry_in_seconds: Optional[int] = None) -> None:
        now = datetime.now(timezone.utc)
        retry_at = (now + timedelta(seconds=retry_in_seconds)).isoformat() if retry_in_seconds else None
        self._run(
            "UPDATE omnispace_scheduler_leases SET last_run_at = ?, last_status = ?, expires_at = COALESCE(?, expires_at) WHERE job_name = ?",
            (now.isoformat(), status, retry_at, job_name),
        )

    def scheduler_runs(self) -> Dict[str, Dict[str, Any]]:
        """When each job last ran, on whichever machine runs them."""
        with self._db() as db:
            rows = db.execute("SELECT job_name, last_run_at, last_status FROM omnispace_scheduler_leases").fetchall()
        return {name: {"last_run_at": str(ran) if ran else None, "last_status": status} for name, ran, status in rows}

    # ------------------------------------------------------------------
    # Health
    # ------------------------------------------------------------------
    def problems(self) -> List[str]:
        """What the operator should fix. Shown on the public readiness page, so it names nobody."""
        found = [] if self.rls_role_audit["safe"] else [
            "The app's database role ignores the walls between institutions (row-level security). "
            "Use an ordinary role in DATABASE_URL. See README, Database role."
        ]
        with self._guard:
            strange = max((len(copy.changed_outside) for copy in self._copies.values()), default=0)
        if strange:
            found.append(f"{strange} encrypted record(s) were changed outside the app and cannot be opened. Put them back from a backup.")
        return found

    def verify_rls_role_safety(self) -> Dict[str, Any]:
        with plain_errors():
            self.rls_role_audit = self.database.role_check()
        return self.rls_role_audit

    def ping(self) -> Dict[str, Any]:
        """For the readiness page."""
        began = time.perf_counter()
        error = None
        try:
            self._one("SELECT 1", ())
        except DatabaseUnavailableError as exc:
            error = str(exc)
        return {
            "db_ok": error is None,
            "db_backend": self.backend,
            "db_ping_ms": round((time.perf_counter() - began) * 1000.0, 2),
            "db_error": error,
            "rls_role_safe": self.rls_role_audit["safe"],
        }

    def status(self) -> Dict[str, Any]:
        return {"backend": self.backend}
