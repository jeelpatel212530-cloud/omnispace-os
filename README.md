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
uvicorn backend.main:app --reload --port 8000
```

Open **http://localhost:8000** in your browser.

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
     4. On startup, OmniSpace automatically initializes `db/omnispace_neon_schema.sql` and saves every change to Neon PostgreSQL (and falls back cleanly to local SQLite if `DATABASE_URL` is unset).
   - *(Optional)* Add environment variable `GEMINI_API_KEY` from [Google AI Studio](https://aistudio.google.com/) if you also want live Gemini LLM responses alongside the built-in zero-cost tool-calling engine.
   - Click **Deploy Web Service**.

---

## Run Automated Tests (Zero External Dependencies)

```bash
python3 -m unittest discover -s tests -v
```
