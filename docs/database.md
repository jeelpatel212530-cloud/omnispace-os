# Database

Made by `scripts/make_reference.py` from `db/schema.sql` and `backend/layout.py`.

PostgreSQL in production, a SQLite file for trying things out. The app creates the tables at its start. In PostgreSQL row-level security lets a request see only the rows of its institution, so the app needs a role that is no superuser (README, *Storage, Encryption and Backups*).

```mermaid
flowchart LR
  I[Institution] --> R[omnispace_records<br>one row for each thing]
  I --> L[omnispace_logs<br>what happened]
  I --> H[omnispace_occupancy_hours<br>sensor counts by the hour]
  R -- over for a while --> A[omnispace_archive]
  I --> V[omnispace_versions<br>a counter for each institution]
```

## Tables

| Table | What for | Columns |
|---|---|---|
| `omnispace_records` | What institutions own, one row per record. body is NULL once a record is deleted. | id, tenant_id, collection, record_id, body, seq, updated_at |
| `omnispace_logs` | Logs: rows are only added, and removed when they pass the institution's retention. | id, tenant_id, collection, body, seq, created_at |
| `omnispace_occupancy_hours` | Sensor readings added up per room and hour, in the institution's own time (backend/occupancy.py). | tenant_id, space_id, day, hour, readings, devices, booked, booked_empty, booked_devices, most_devices |
| `omnispace_archive` | Classes, repairs, visitor passes and guest codes that are long over (backend/archive.py). | tenant_id, collection, record_id, body, over_since |
| `omnispace_files` | Pictures, videos and sounds that institutions show in their buildings in 3D, as base64 text (backend/own_files.py). | tenant_id, file_id, data |
| `omnispace_versions` | The number of the last saved change per institution. epoch goes up when its data was replaced as a whole. | tenant_id, seq, epoch |
| `omnispace_state_store` | Up to December 2026 everything was one text in this table. It is kept as a safety copy and never written. | state_key, payload, updated_at |
| `omnispace_users` | People and sign-in. | email, sub, name, picture, tenant_id, role, provider, last_login_at, show_role_publicly, account_id |
| `omnispace_revoked_tokens` |  | jti, exp, reason, revoked_at |
| `omnispace_role_switch_state` |  | email, enabled, updated_at |
| `omnispace_kiosk_tokens` |  | token_id, tenant_id, space_id, zone_id, token_hash, label, revoked, revoked_reason, created_at, expires_at |
| `omnispace_idempotency_keys` | Answers already given to a request a tablet may send twice. | tenant_id, idempotency_key, route, response_json, created_at |
| `omnispace_scheduler_leases` | Which process runs a background job, so that only one does. | job_name, holder_id, acquired_at, expires_at, last_run_at, last_status |

## Collections in `omnispace_records`

65 collections. A new one needs no migration.

| Collection | Where to read more |
|---|---|
| `organizations` |  |
| `campuses` |  |
| `buildings` |  |
| `floors` |  |
| `zones` |  |
| `spaces` |  |
| `ap_mappings` |  |
| `space_live_state` |  |
| `schedules` |  |
| `building_transit_matrix` |  |
| `assets` |  |
| `work_orders` |  |
| `guest_tokens` |  |
| `overflow_pool` |  |
| `governance_state` |  |
| `tenant_vaults` |  |
| `storage_connections` |  |
| `personal_vaults` |  |
| `org_workspaces_data` |  |
| `org_profiles` |  |
| `disciplines` |  |
| `centers_of_excellence` |  |
| `campus_areas` |  |
| `spatial_opt_in` |  |
| `platform_access` |  |
| `platform_access_log` | not a Log: each line counts its uses. platform_access.py says how long it is kept |
| `org_vertical_profiles` |  |
| `gatepasses` | saved encrypted, backend/sealed_records.py |
| `gate_parking_telemetry` |  |
| `shift_rosters` |  |
| `sla_policies` |  |
| `kiosk_sync_ids` |  |
| `notification_configs` |  |
| `waiting_messages` | to be sent, or tried again |
| `voice_configs` |  |
| `data_sources` |  |
| `exam_plans` | backend/exams.py |
| `exam_needs` | backend/exam_seats.py, encrypted |
| `tasks` | backend/supervisor.py |
| `looks` | backend/institution_parts.py |
| `year_events` | backend/year.py |
| `campus_roads` | backend/campus_maps.py |
| `subject_colours` | backend/subject_colours.py |
| `teacher_names` | backend/teachers.py |
| `festive` | backend/festive.py: which animations run when. The platform's own row is for the sign-in page |
| `festive_own` | with their small pictures |
| `foresight` | backend/foresight.py |
| `building_plans` | backend/building_plans.py |
| `building_models` | backend/way_inside.py |
| `interiors` | backend/interiors.py |
| `own_files` | backend/own_files.py, without the content |
| `architect_projects` | backend/architect.py, without the lines of the drawings |
| `building_plan_versions` | one for each change, never changed itself |
| `building_plan_pictures` | the drawing that a floor was read from, backend/plan_reading.py |
| `room_plans` | backend/allocation.py |
| `local_passwords` | scrypt hashes, see backend/local_accounts.py |
| `agent_settings` | backend/operations_agent.py |
| `agent_proposals` |  |
| `knowledge_documents` | backend/knowledge.py, the text encrypted |
| `attendance_settings` |  |
| `student_groups` |  |
| `attendance_records` |  |
| `attendance_totals` |  |
| `attendance_requests` | students ask for a correction, backend/attendance_codes.py |
| `staff_days` |  |

## Logs in `omnispace_logs`

| Log | Entries kept for each institution |
|---|---|
| `occupancy_logs` | 1,000,000 |
| `event_feed` | 500 |
| `override_events` | 5,000 |
| `audit_verifications` | 5,000 |
| `predictive_alerts` | 100 |
| `copilot_audit` | 1,000 |
| `ai_usage_log` | 20,000 |
| `triage_audit` | 5,000 |
| `security_audit_log` | 5,000 |
| `audit_trail` | 5,000 |
| `sla_audit_log` | 5,000 |
| `sustainability_logs` | 10,000 |
| `notification_dispatch_log` | 1,000 |
| `voice_audit_log` | 1,000 |
| `spatial_training_pairs` | 1,000 |
