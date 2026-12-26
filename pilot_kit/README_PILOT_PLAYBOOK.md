# OmniSpace Single-Block Pilot Dry Run Playbook (Day 0 to Day 14)

Use this kit to run a controlled 2-week pilot on **one real academic block (5 to 10 rooms)** before rolling out campus-wide.

## What Is Included
- `pilot_kit/sample_block_timetable.ics` — Ready-to-import RFC 5545 calendar timetable for East Academic Block (`LH-204`, `SH-201`, `SH-202`, `SH-203`, `LAB-205`, `WET-206`, `WH-101`).
- `pilot_kit/sample_block_timetable.csv` — The same kind of timetable as a spreadsheet file. The format is explained below.
- `pilot_kit/baseline_spotcheck_tracker.csv` — 2-week manual walk-through log comparing OmniSpace `SHADOW_RECOMMEND` flags against physical room checks.
- `scripts/generate_pilot_kit.py` — One-command CLI that validates health, imports your `.ics` or `.csv`, downloads the printable QR plaque HTML sheet + sample PNG, and writes a room-by-room PWA Kiosk URL manifest.

---

## Timetable as a Spreadsheet (CSV)

One line is one weekly class. Save the sheet as CSV. The first line names the columns:

| Column | Needed | How to write it |
|---|---|---|
| `course_code` | yes | `CS-301`. Shown on the door. A name with the word "exam" gets exam priority. |
| `room_code` | yes | Exactly the room's code in OmniSpace, for example `LH-204` |
| `day` | yes | `Monday`, or several: `Mon/Wed/Fri` |
| `start_time`, `end_time` | yes | Campus time, `09:30` or `2:00 PM`. `2:00` is the afternoon if nothing in the file is written like `14:00` |
| `group` | no | The section that sits in the class, for example `CSE 4A`. Then the file is only about the sections in it |
| `expected_headcount` | no | Number of people. Warns when the room is too small. |
| anything else | no | Not used. Columns with names, emails or phone numbers are left out. |

`POST /api/v1/etl/sanitize-csv` with `tenant_id`, `csv_text`, `first_day` and `last_day` (`2027-01-04`) shows what would happen:
wrong lines with their line number, classes that overlap, and how many classes would be added or cancelled. Nothing changes yet.
Send the same with `"apply": true` to add the classes. Wrong lines are left out; the others are added.

Sending the file again adds nothing twice. If you correct a line and send it again, the wrong classes of that course are cancelled,
so list all weekly classes of a course in one file, or name the sections in the column `group`. Enter holidays and vacations once under *Timetable and booking > Days without classes*: the weekly timetable makes a pause on them.

---

## Step-by-Step 14-Day Runbook

### Day 0: Provision & Print (30 Minutes)
1. **Run the Pilot Kit Generator** against your live deployment (or local server):
   ```bash
   python scripts/generate_pilot_kit.py \
     --base-url omnispace-os.onrender.com \
     --tenant-id horizon-univ \
     --building-id bldg-east \
     --ics pilot_kit/sample_block_timetable.ics \
     --out-dir pilot_kit/output
   ```
   *(If your registrar gives you a spreadsheet, pass `--csv pilot_kit/sample_block_timetable.csv --first-day 2027-01-04 --last-day 2027-05-14` instead.)*
2. **Print Door QR Plaques**: Open `pilot_kit/output/qr_plaques_sheet.html` in Chrome/Safari -> **Print -> Save as PDF** (100% scale, A4/Letter) -> laminate and mount outside each pilot room door.
3. **Mount 1 Tablet or Phone in PWA Kiosk Mode**:
   - Open the room URL from `pilot_kit/output/kiosk_urls.md` (format: `/kiosk/<tenant_id>/<space_id>`).
   - Tap **Share -> Add to Home Screen** (iOS) or **Install App** (Android/Chrome) so it runs full-screen with offline Service Worker caching.
   - Verify the live SSE badge turns green, toggle Airplane Mode, tap **Check In** or **Report Fault**, and confirm the queued action syncs cleanly once Wi-Fi returns.
4. **Configure Outbound Alerts (Optional)**: In **Tab OPS -> Outbound Notification Dispatch**, add your facilities Slack/Discord/Teams webhook (or SMTP/WhatsApp credentials) and click **Send Test Ping**.

### Days 1–7: Shadow Mode Baseline (`SHADOW_RECOMMEND`)
1. Confirm the pilot building is set to **`SHADOW_RECOMMEND`** (Tab 3 -> Building Operational Mode). In Shadow Mode, OmniSpace logs ghost-room release recommendations without cancelling live reservations.
2. Perform **2 physical walk-through spot checks per day** across the pilot block and record them in `pilot_kit/baseline_spotcheck_tracker.csv` (and log them in Tab 6 -> Pilot Spot Check or `POST /api/v1/pilot/spot-check`).
3. Verify zero false positives on safety-excluded rooms (`wet_lab`, `server_room`, `icu`, `operating_theatre`)—confirm BMS throttling remains locked (`423 Locked`).

### Days 8–14: Active Release & Registrar Audit (`ACTIVE_RELEASE`)
1. Once Shadow Mode accuracy exceeds **85%** over >= 10 spot checks, switch the pilot building to **`ACTIVE_RELEASE`**.
2. Instructors tap **Check In** or **Early Release** on the door QR / Kiosk; unattended bookings auto-release to the shared overflow pool after the 15-minute grace window and trigger `GHOST_ROOM_RELEASED` notifications.
3. On Day 14, open **Tab 6 -> Pilot Audit Report** (`GET /api/v1/pilot/audit-report?tenant_id=horizon-univ`) to export:
   - Total spot-check accuracy (%)
   - Wasted room-hours recovered
   - Estimated kWh and kg CO2e saved (Tab OPS -> Sustainability)
   - BMS validation unlock readiness (`POST /api/v1/bms/unlock`)
