# OmniSpace OS — Unified 6-Phase Institutional Operating System Web App

A complete, runnable, 100% free-to-host full-stack web application unifying all 6 engineering phases of **OmniSpace**:

1. **Multi-Tenant Foundation & Hierarchy**: Tenant RLS isolation (*Horizon University* vs. *Apex Coaching*), RBAC + auto-expiring `guest_tokens`, cascading wing/floor closures, and `SAAS | BYOC | ON_PREM` Service Adapter switching.
2. **Grid Builder, Sanitized Legacy ETL & Smart Scheduler**: No-CAD room publishing to normalized SVG, GDPR/India DPDP Act PII CSV scrubber + ghost-room anomaly detector, and priority-preemption scheduler with `building_transit_matrix` walking buffers.
3. **Privacy-First Telemetry & Ghost-Room Engine**: Rotating zero-PII QR door plaques, opt-in Wi-Fi router polling toggle, hardened zero-PII IoT webhook validator (rejects PII with HTTP `422`), and `BASELINE_ONLY` / `SHADOW_RECOMMEND` / `ACTIVE_RELEASE` ghost evaluation.
4. **Equipment Inventory, Work Orders & Command UI**: Interactive 4-color SVG digital twin, room-indexed runtime tracker with predictive exam-risk alerts, automatic `EQUIPMENT_FAULT` ticket routing, and Student/Employee Routing View.
5. **Embedded AI Co-Pilot, Statistical Models & Safeguarded BMS**: RBAC-scoped tool-calling AI Co-Pilot (works out-of-the-box for free with zero API key, plus optional free `GEMINI_API_KEY` or Tier 3 CPU-only disabled mode), Space-Hoarding Broker, Predictive Schedule Right-Sizing, Recommend-First BMS/HVAC with hard-coded `bms_exclusion_zone` safeguards (`423 Locked`), and Emergency Triage View (`428` statutory disclaimer gate).
6. **IP Hardening, Cross-Tier Migration & Pilot Audit**: `omnispace-migrate` encrypted snapshot simulator (`< 1 hr` SLA) and Single-Block Pilot **"X Wasted Room-Hours Recovered"** report generator.

---

## Run Locally (Free)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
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
| `CONNECTOR_API_KEY` | Lets sensors and the Wi-Fi collector send counts. At least 16 random characters. |
| `MASTER_OWNER_EMAIL` | Your own Google email. Without it nobody has the top platform role. |
| `ALLOWED_EMAIL_DOMAINS` | Who can join without an invitation, for example `college.edu=horizon-univ`. Leave empty for invited people only. |
| `TRUSTED_PROXY_HOPS` | Number of proxies in front of the app: `1` on Render or behind Caddy, `0` if there are none. |
| `CAMPUS_TIMEZONE` | Time zone for kiosks and staff shifts. Default `Asia/Kolkata`. |

Run one server worker (`WEB_CONCURRENCY=1`) for now. Each worker still keeps its own copy of the data.

**Door kiosks:** select a room as an admin or facility manager, choose **Set Up Door Kiosk**, and open the link once on the tablet.

---

## Who Can See an Institution's Data

- **Each institution's data belongs to it.** Rooms, 2D/3D models, timetables, people, visitors and documents are closed to the platform owner and master admins.
- **Its admin decides.** Under *Governance > Platform team access* the admin can allow access for a set time, refuse a request, or take access back at once. View-only is the default.
- **Every use is listed** for the admin, by person and area.
- **Never included**, even with permission: changing people, roles or encryption keys, and anyone's personal storage.
- **The platform owner still runs the platform:** creates institutions, appoints platform admins, sees system health, and cannot be demoted.
- The two demo institutions stay open to the platform team until a real person joins them.

This is enforced by the app. Whoever runs the server and its database can still reach the stored data directly, so choose that person carefully and say so in your agreements.

If an institution's only admin has left, add a member's email to `ADMIN_EMAILS` on the server. They become its admin at their next sign-in.

---

## Push to GitHub & Deploy Free on Render (No Credit Card Required)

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
3. Go to **[Render](https://render.com)** → **New +** → **Web Service** (or **Blueprint** using `render.yaml`):
   - Connect your `omnispace-os` GitHub repo.
   - Runtime: **Docker** (automatically uses `Dockerfile`).
   - Instance Type: **Free** (`$0/month`).
   - **Free Neon PostgreSQL Persistence (Double Safety)**:
     1. Create a free database at [Neon](https://neon.tech) (no credit card required).
     2. Copy your PostgreSQL connection string (`postgresql://user:pass@ep-xxx.aws.neon.tech/neondb?sslmode=require`).
     3. In Render's **Environment** tab, add `DATABASE_URL` = your Neon connection string and `AUTO_INIT_SQL=true`.
     4. On startup, OmniSpace automatically initializes `db/omnispace_neon_schema.sql` and saves every change to Neon PostgreSQL (local SQLite is used only when `DATABASE_URL` is unset; if the database cannot be reached, the app stops instead of starting with demo data).
   - *(Optional)* Add environment variable `GEMINI_API_KEY` from [Google AI Studio](https://aistudio.google.com/) if you also want live Gemini LLM responses alongside the built-in zero-cost tool-calling engine.
   - Click **Deploy Web Service**.

---

## Run Automated Tests (Zero External Dependencies)

```bash
pip install pytest httpx
PYTHONPATH=. pytest
```

To include PostgreSQL, set `TEST_DATABASE_URL` to an empty test database first.

The in-browser suite opens at `http://localhost:8000/?e2e=1`. It resets and changes data, so run it only on a test copy.

Check a deployed site from the outside with `bash scripts/smoke_test_live.sh https://your-site.example`.
