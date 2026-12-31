# OmniSpace OS — Unified 6-Phase Institutional Operating System Web App

A complete, runnable, 100% free-to-host full-stack web application unifying all 6 engineering phases of **OmniSpace**:

1. **Multi-Tenant Foundation & Hierarchy**: Tenant RLS isolation (*Horizon University* vs. *Apex Coaching*), RBAC + auto-expiring `guest_tokens`, cascading wing/floor closures, and `SAAS | BYOC | ON_PREM` Service Adapter switching.
2. **Grid Builder, Sanitized Legacy ETL & Smart Scheduler**: No-CAD room publishing to normalized SVG, GDPR/India DPDP Act PII CSV scrubber + ghost-room anomaly detector, and priority-preemption scheduler with `building_transit_matrix` walking buffers.
3. **Privacy-First Telemetry & Ghost-Room Engine**: Rotating zero-PII QR door plaques, opt-in Wi-Fi router polling toggle, hardened zero-PII IoT webhook validator (rejects PII with HTTP `422`), and `BASELINE_ONLY` / `SHADOW_RECOMMEND` / `ACTIVE_RELEASE` ghost evaluation ([when a room is freed, and how a class gets it back](docs/freeing_rooms.md)).
4. **Equipment Inventory, Work Orders & Command UI**: Interactive 4-color SVG digital twin, room-indexed runtime tracker with predictive exam-risk alerts, automatic `EQUIPMENT_FAULT` ticket routing, and Student/Employee Routing View.
5. **Embedded AI Co-Pilot, Statistical Models & Safeguarded BMS**: RBAC-scoped tool-calling AI Co-Pilot (works out-of-the-box for free with zero API key, plus optional free `GEMINI_API_KEY` or Tier 3 CPU-only disabled mode), Space-Hoarding Broker, Predictive Schedule Right-Sizing, Recommend-First BMS/HVAC with hard-coded `bms_exclusion_zone` safeguards (`423 Locked`), and Emergency Triage View (`428` statutory disclaimer gate).
6. **Move to Your Own Server & Pilot Audit**: one encrypted file that takes an institution to its own server with everything in it, and the Single-Block Pilot **"X Wasted Room-Hours Recovered"** report generator.

---

## Guides

[What is there and what is not](docs/FEATURE_MATRIX.md) · [How it is built](docs/SYSTEM_ARCHITECTURE.md) · [Installing](docs/installation_guide.md) · [Admins](docs/admin_guide.md) · [Branches in other places](docs/branches.md) · [Students, teachers, facility managers](docs/user_guide.md) · [Demo data](docs/demo_data.md) · [API](docs/api.md) · [Database](docs/database.md)

## Run Locally (Free)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --require-hashes -r requirements.lock
./start.sh
```

Open **http://localhost:8000** in your browser. `start.sh` runs in demo mode: login is off and sample data is loaded, so never use it on a server.

## Try Everything with a Test Institution

```bash
./.venv/bin/python scripts/test_campus.py
```

Open **http://localhost:8010/test-login** and choose who to be: the institution's owner, a manager, a teacher, a student, the platform owner, or an admin from another institution. Login is on, as in production, but these invented people need no Google account. It uses its own database file and only answers on your computer. Add `--fresh` to start again.

---

## Settings a Real Installation Needs

The app refuses to start without the first two, and refuses to start with login switched off.

| Setting | What it is for |
|---|---|
| `JWT_SECRET` | Signs logins, gate passes and door codes. At least 32 random characters. Changing it signs everyone out and voids printed codes. |
| `CONNECTOR_API_KEY` | Lets sensors and the Wi-Fi collector send counts of people, and nothing else. It ends for an institution as soon as its admin makes a key under *Room sensors*, and on a shared server (`DEPLOY_MODE=saas`) as soon as somebody of the institution has signed in. A key made there works only for that institution and for one purpose: counts, attendance, or timetables and other lists. At least 16 random characters. |
| `MASTER_OWNER_EMAIL` | Your own Google email. Without it nobody has the top platform role. |
| `ALLOWED_EMAIL_DOMAINS` | Who can join without an invitation, for example `college.edu=horizon-univ`. Leave empty for invited people only. |
| `DATA_ENCRYPTION_SECRET` | Protects each institution's encryption keys. At least 32 random characters. See *Encryption* before changing it. |
| `BACKUP_KEY` | Encrypts backup files. At least 32 random characters. Without it no backups are made. |
| `TRUSTED_PROXY_HOPS` | Number of proxies in front of the app: `1` on Render or behind Caddy, `0` if there are none. |
| `LOADED_DATA_MB` | How much memory rooms, classes and plans of all institutions together may take on this server, about. Above it only those in use are loaded, see [docs/branches.md](docs/branches.md). Default `100`, right for a server with 512 MB; an own server with several GB can take `1000`. |
| `SOLVE_HERE_UP_TO` | How large a plan of rooms or exams this server works out itself, in variables of the solver. Default `0`: every plan. `deploy/render.yaml` sets `25000`; what is larger needs a computer of the institution, see [docs/campus_computers.md](docs/campus_computers.md). |
| `RATE_LIMIT_AUTH_RPM` | Sign-in requests one network address may make in a minute. Default `30`, which is about ten people; `deploy/render.yaml` sets `600`, because a campus often has one address for everybody. |
| `CAMPUS_TIMEZONE` | Time zone for kiosks and staff shifts. Default `Asia/Kolkata`. |

**Door kiosks:** select a room as an admin or facility manager, choose **Set Up Door Kiosk**, and open the link once on the tablet.

---

## Who Can See an Institution's Data

- **Each institution's data belongs to it.** Rooms, 2D/3D models, timetables, people, visitors and documents are closed to the platform owner and master admins.
- **Its admin decides.** Under *People and permissions > Access for the platform team* the admin can allow access for a set time, refuse a request, or take access back at once. View-only is the default.
- **Every use is listed** for the admin, by person and area.
- **Never included**, even with permission: changing people, roles or encryption keys, and anyone's personal storage.
- **The platform owner still runs the platform:** creates institutions, appoints platform admins, sees system health, and cannot be demoted.
- The two demo institutions stay open to the platform team until a real person joins them.

This is enforced by the app. Whoever runs the server and its database can still reach the stored data directly, so choose that person carefully and say so in your agreements.

If an institution's only admin has left, add a member's email to `ADMIN_EMAILS` on the server. They become its admin at their next sign-in.

---

## Storage, Encryption and Backups

**Where data lives.** In PostgreSQL when `DATABASE_URL` is set, otherwise in a local SQLite file for trying things out. Every record is a row that belongs to one institution. PostgreSQL itself refuses to show or change another institution's rows (row-level security). The tables are described in `db/schema.sql`; the app creates them at start-up.

**Database role.** PostgreSQL does not apply those walls to superusers, nor to roles with `BYPASSRLS`, such as the one Neon creates for you. Give the app an ordinary role. Run this once in Neon's SQL editor, then use the new role and password in `DATABASE_URL`:

```sql
CREATE ROLE omnispace_app LOGIN PASSWORD 'put-a-long-random-password-here';
GRANT omnispace_app TO CURRENT_USER;
GRANT USAGE, CREATE ON SCHEMA public TO omnispace_app;
DO $$
DECLARE t TEXT;
BEGIN
  FOR t IN SELECT tablename FROM pg_tables WHERE schemaname = 'public' AND tablename LIKE 'omnispace\_%' LOOP
    EXECUTE format('ALTER TABLE public.%I OWNER TO omnispace_app', t);
  END LOOP;
END $$;
```

`/health/ready` lists this and other things to fix under `problems`. The on-premise stack makes the role by itself.

**Workers.** `WEB_CONCURRENCY` sets how many run (1 unless you change it, 2 on-premise). Each keeps a copy of the data in memory: allow 500 MB each for a campus of 1,500 rooms and 20,000 classes. Changes to one institution are made one at a time, across all workers. `WEB_CONCURRENCY` times `DB_POOL_MAX_SIZE` must stay below the database's connection limit.

**Background jobs** (overdue repairs, empty rooms, messages that are still waiting, the daily archive and backup) run once per interval however many workers there are. With `ENABLE_EMBEDDED_SCHEDULER=false` a process leaves them to another one; the on-premise stack runs them in `omnispace-scheduler`.

**Old records.** Classes, visitor passes and guest codes 30 days after they are over, and repairs 90 days after they are finished, move to an archive once a day, so the daily data stays small and fast. Staff can search and download them (`GET /api/v1/records/{institution}/older`). They are deleted after 3 years, visitor passes and guest codes after 180 days, unless the institution's admin chooses otherwise (`PUT /api/v1/records/{institution}/keep`, 90 days to 10 years).

**Sensor counts** are added up per room and hour as they arrive, and the hours are kept for 400 days. Advice about unused rooms comes from those, and only for hours seen on at least three different days.

**Messages** (webhook, e-mail, WhatsApp) are saved together with the change they are about, and sent right after. One that does not arrive is tried again for about 17 hours; the log shows what is waiting. On an institution's own server (`DEPLOY_MODE=onprem`, or `byoc` in its own cloud) messages, voice and AI servers may also have internal addresses; on a shared server never.

**Request limits** count per person, for all workers together.

**Logs** keep the newest entries of each institution: 1,000,000 single sensor counts, 10,000 energy entries, 5,000 security, repair-escalation, early-release, triage and spot-check entries, 1,000 assistant, voice, notification and training entries, 500 live events and 500 lines about the platform team's access, 100 equipment alerts. Older ones are removed once a day.

### Encryption

Documents, tasks, the institution's profile, cloud passwords and personal storage are encrypted with the institution's own key. That key is protected by `DATA_ENCRYPTION_SECRET`, which is not in the database, so a copy of the database alone cannot be read. Without that setting `JWT_SECRET` is used. Attendance of students and staff and visitor passes are encrypted in the same way; what a server saved before that is encrypted at its next start, and an older version of the app cannot read it any more. Still readable in a copy of the database: names, addresses and roles of the members (needed for signing in), the timetable, repairs, bookings, and on which day an address has an entry for staff attendance. So the disk of the server should be encrypted too. Keys held at AWS, Azure, Google or HashiCorp are not available yet.

If you change the secret, or set `DATA_ENCRYPTION_SECRET` for the first time on a server that already runs, protected data cannot be opened until you run this once:

```bash
OLD_SECRET='the previous one (or JWT_SECRET)' DATA_ENCRYPTION_SECRET='the new one' DATABASE_URL='...' python scripts/reencrypt.py
```

### Backups

A backup is one encrypted file with everything: rooms, timetables, people, roles, visitors, repairs, logs, accounts. `BACKUP_KEY` encrypts it. **Keep copies of `BACKUP_KEY` and `DATA_ENCRYPTION_SECRET` in a safe place away from the server and the backups. Without them a backup is worthless.**

```bash
BACKUP_KEY='...' DATABASE_URL='...' python scripts/backup.py --to /path/to/folder
BACKUP_KEY='...' DATABASE_URL='...' python scripts/restore.py /path/to/folder/omnispace-everything-....json
```

- Restoring reads the result back and compares it with the backup. If anything differs, nothing is changed.
- It refuses to overwrite data unless you add `--replace`. `--institution horizon-univ` restores only that one and leaves the others alone. The app can keep running.
- The file an institution's admin downloads under *Vault* holds that institution's whole data and is restored the same way.
- With `BACKUP_DIR` set, the daily job writes a backup there, proves it by restoring it into a temporary database, and keeps the newest 30. The on-premise stack uses the folder `backups` next to the compose file (`BACKUP_HOST_DIR`), which user 10001 must be able to write to: `mkdir backups && sudo chown 10001 backups`.
- **Render's disk is emptied at every deploy**, so `BACKUP_DIR` is no use there. Run `scripts/backup.py` every day on another computer instead.

### A backup in the institution's own cloud

Its admin connects a storage under *Records and settings > Connect your own storage* and chooses *Keep a backup here every day*. The first copy goes at once; it must work before the daily ones are switched on. The key that opens the copies is shown once to that admin, so an institution can always take its data and leave. Amazon S3, S3-compatible storage, Google Cloud Storage (HMAC key) and Azure (container link).

### Moving an institution to its own server

Its admin makes a file under *Migration*, and sees a key that opens only that file. On the new server, which has secrets of its own:

```bash
MOVE_KEY='the key' DATABASE_URL='...' DATA_ENCRYPTION_SECRET='...' python scripts/restore.py omnispace-move-....json
```

For an institution's own cloud account there is a ready setup in [deploy/own-cloud](deploy/own-cloud/README.md). Connecting a college's own database, spreadsheets or ERP: [docs/connect_your_data.md](docs/connect_your_data.md).

Neither server learns the other's secrets. Compare the numbers shown on both sides before the old copy is deleted.

`python scripts/verify_restore_drill.py` checks that the present database can be backed up and restored, without changing it.

### Upgrading from a version that saved everything as one text (before 26 December 2026)

1. **Suspend the running app first.** Whatever the old version saves after the move is lost.
2. Set `DATA_ENCRYPTION_SECRET` and `BACKUP_KEY`. Remove `AUTO_INIT_SQL` and `REDIS_URL`; they are no longer used.
3. Start the new version. The first start moves the data into rows, checks that nothing is missing, and encrypts protected data with new keys. If the check fails it stops and changes nothing.
4. Open `/health/ready`, fix what it lists under `problems`, and make a backup.

The old text stays in the table `omnispace_state_store` as a safety copy. It still holds the old, weakly protected keys, so remove it once you trust a backup: `DELETE FROM omnispace_state_store; DROP TABLE IF EXISTS omnispace_db_snapshots;`. Going back to the old version means going back to that text: changes made since the move are not in it.

---

## Push to GitHub & Deploy Free on Render (No Credit Card Required)

For the first deploy of this version onto the existing service, with every setting, the costs and what can go wrong: [docs/first_deploy_render.md](docs/first_deploy_render.md).

1. Create a new empty repository on GitHub (e.g., `omnispace-os`).
2. Push this folder:
   ```bash
   git init
   git add .
   git commit -m "Initial commit: OmniSpace 6-phase unified web app"
   git branch -M main
   git remote add origin https://github.com/<your-username>/omnispace-os.git
   git push -u origin main
   ```
3. Go to **[Render](https://render.com)** → **New +** → **Web Service** (or **Blueprint**: put `deploy/render.yaml` in the place of `render.yaml` first, which is still the one of the old version):
   - Connect your `omnispace-os` GitHub repo.
   - Runtime: **Docker** (automatically uses `Dockerfile`).
   - Instance Type: **Free** (`$0/month`).
   - **Free Neon PostgreSQL Persistence (Double Safety)**:
     1. Create a free database at [Neon](https://neon.tech) (no credit card required).
     2. Copy your PostgreSQL connection string (`postgresql://user:pass@ep-xxx.aws.neon.tech/neondb?sslmode=require`).
     3. In Render's **Environment** tab, add `DATABASE_URL` = your Neon connection string, `DATA_ENCRYPTION_SECRET` and `BACKUP_KEY`.
     4. On startup, OmniSpace creates its tables and from then on saves every change to Neon PostgreSQL. If the database cannot be reached, the app stops instead of starting with demo data. Then give the app its own role: see *Database role* above.
   - *(Optional)* Add environment variable `GEMINI_API_KEY` from [Google AI Studio](https://aistudio.google.com/) if you also want live Gemini LLM responses alongside the built-in zero-cost tool-calling engine.
   - Click **Deploy Web Service**.

---

## Run Automated Tests (Zero External Dependencies)

```bash
pip install pytest httpx
PYTHONPATH=. pytest
```

To run everything on PostgreSQL as well, set `TEST_DATABASE_URL` to any database on a test server whose role may create databases. The tests make their own databases there and remove them again. `tests/test_storage_postgres.py` starts real servers; add `-s` to see the measured times.

The in-browser suite opens at `http://localhost:8000/?e2e=1`. It resets and changes data, so run it only on a test copy.

Check a deployed site from the outside with `bash scripts/smoke_test_live.sh https://your-site.example`.
