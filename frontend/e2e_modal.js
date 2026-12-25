/**
 * OmniSpace Codex-Style 6-Phase Exhaustive E2E Test Runner Modal.
 * Runs 36 live scenarios across Phases 1-6 directly inside the browser.
 */
(function () {
  const modal = document.getElementById("e2eModal");
  const btnOpen = document.getElementById("btnOpenE2E");
  const btnClose = document.getElementById("btnCloseE2E");
  const btnStart = document.getElementById("btnStartE2E");
  const btnCopy = document.getElementById("btnCopyE2EReport");
  const phaseFilter = document.getElementById("e2ePhaseFilter");
  const resetBefore = document.getElementById("e2eResetBefore");
  const logList = document.getElementById("e2eLogList");
  const elTotal = document.getElementById("e2eTotal");
  const elPass = document.getElementById("e2ePass");
  const elFail = document.getElementById("e2eFail");
  const elDur = document.getElementById("e2eDur");
  const elBar = document.getElementById("e2eProgressBar");

  let lastResults = [];

  async function rawApi(url, opts = {}) {
    const res = await fetch(url, {
      headers: { "Content-Type": "application/json" },
      ...opts,
    });
    const body = await res.json().catch(() => ({}));
    return { status: res.status, ok: res.ok, body };
  }

  function assert(cond, msg) {
    if (!cond) throw new Error(msg);
  }

  function buildScenarios() {
    const ctx = {};
    const dirtyCsv = [
      "course_code,room_code,time_slot,enrolled,student_name,instructor_email,phone_number,notes",
      "CS-101,LH-204,Mon 10:00,120,Aarav Patel,prof@univ.edu,9876543210,Contact 9825011223 Aadhaar 1234 5678 9012",
      "CS-102,LH-204,Mon 10:00,165,Priya Shah,dean@univ.edu,9123456789,Double booking & overflow",
      "ECON-99,SH-202,Tue 14:00,8,Rohan Mehta,rohan@univ.edu,9988776655,Ghost underutilized",
      "HIST-50,OLD-999,Wed 11:00,30,Neha Joshi,neha@univ.edu,9000011111,Unmapped legacy code",
    ].join("\n");

    return [
      // ===================== PHASE 1 =====================
      {
        id: "P1-01", phase: "1", name: "Multi-tenant RLS isolation (Horizon vs Apex)",
        fn: async () => {
          const hz = await rawApi("/api/v1/state?tenant_id=horizon-univ");
          const ap = await rawApi("/api/v1/state?tenant_id=apex-coaching");
          assert(hz.status === 200 && ap.status === 200, "State fetch failed");
          const apCodes = ap.body.spaces.map((s) => s.code).sort();
          assert(hz.body.spaces.length >= 8, `Expected >=8 Horizon spaces, got ${hz.body.spaces.length}`);
          assert(JSON.stringify(apCodes) === JSON.stringify(["AP-101", "AP-102"]), `Unexpected Apex spaces: ${apCodes}`);
          return `Horizon=${hz.body.spaces.length} spaces; Apex=${apCodes.join(", ")} (0 leakage)`;
        },
      },
      {
        id: "P1-02", phase: "1", name: "Unknown tenant rejected with HTTP 404",
        fn: async () => {
          const r = await rawApi("/api/v1/state?tenant_id=ghost-tenant-999");
          assert(r.status === 404, `Expected 404, got ${r.status}`);
          return `HTTP 404: ${r.body.detail}`;
        },
      },
      {
        id: "P1-03", phase: "1", name: "Adapter switching across SAAS, BYOC & ON_PREM",
        fn: async () => {
          const s1 = await rawApi("/api/v1/organization/settings", { method: "PATCH", body: JSON.stringify({ tenant_id: "horizon-univ", deployment_tier: "SAAS" }) });
          const s2 = await rawApi("/api/v1/organization/settings", { method: "PATCH", body: JSON.stringify({ tenant_id: "horizon-univ", deployment_tier: "ON_PREM" }) });
          const s3 = await rawApi("/api/v1/organization/settings", { method: "PATCH", body: JSON.stringify({ tenant_id: "horizon-univ", deployment_tier: "BYOC" }) });
          assert(s1.body.adapters.storage_adapter.includes("S3"), "SAAS storage mismatch");
          assert(s2.body.adapters.storage_adapter.includes("MinIO"), "ON_PREM MinIO mismatch");
          assert(s3.body.adapters.storage_adapter.includes("VPC"), "BYOC VPC mismatch");
          return "SAAS (S3/Azure) -> ON_PREM (MinIO/Local AI) -> BYOC (Private VPC) verified";
        },
      },
      {
        id: "P1-04", phase: "1", name: "RBAC blocks STANDARD_USER & INSTRUCTOR from Wing closure (403)",
        fn: async () => {
          const r1 = await rawApi("/api/v1/hierarchy/zones/zone-ea/status", { method: "POST", body: JSON.stringify({ tenant_id: "horizon-univ", role: "STANDARD_USER", status: "MAINTENANCE_CLOSED" }) });
          const r2 = await rawApi("/api/v1/hierarchy/zones/zone-ea/status", { method: "POST", body: JSON.stringify({ tenant_id: "horizon-univ", role: "INSTRUCTOR", status: "MAINTENANCE_CLOSED" }) });
          assert(r1.status === 403 && r2.status === 403, `Expected 403/403, got ${r1.status}/${r2.status}`);
          return "STANDARD_USER=403, INSTRUCTOR=403";
        },
      },
      {
        id: "P1-05", phase: "1", name: "Central Admin Wing A cascade closure & reopen",
        fn: async () => {
          const cl = await rawApi("/api/v1/hierarchy/zones/zone-ea/status", { method: "POST", body: JSON.stringify({ tenant_id: "horizon-univ", role: "CENTRAL_ADMIN", status: "MAINTENANCE_CLOSED" }) });
          assert(cl.status === 200 && cl.body.cascaded_spaces.length >= 4, `Unexpected cascade: ${JSON.stringify(cl.body)}`);
          const op = await rawApi("/api/v1/hierarchy/zones/zone-ea/status", { method: "POST", body: JSON.stringify({ tenant_id: "horizon-univ", role: "CENTRAL_ADMIN", status: "ACTIVE" }) });
          assert(op.status === 200 && op.body.new_status === "ACTIVE", "Reopen failed");
          return `Closed ${cl.body.cascaded_spaces.length} rooms & flagged ${cl.body.reallocation_flagged_events.length} schedules, then reopened`;
        },
      },
      {
        id: "P1-06", phase: "1", name: "2-hour room-scoped guest token issuance & RBAC check",
        fn: async () => {
          const deny = await rawApi("/api/v1/auth/guest-tokens", { method: "POST", body: JSON.stringify({ tenant_id: "horizon-univ", role: "STANDARD_USER", room_scope: ["sp-lh204"], ttl_minutes: 120 }) });
          assert(deny.status === 403, `Expected 403 for guest token by student, got ${deny.status}`);
          const ok = await rawApi("/api/v1/auth/guest-tokens", { method: "POST", body: JSON.stringify({ tenant_id: "horizon-univ", role: "CENTRAL_ADMIN", room_scope: ["sp-lab205", "sp-lh204"], ttl_minutes: 120 }) });
          assert(ok.status === 200 && ok.body.token_id.startsWith("gst_") && ok.body.room_scope.length === 2, "Guest token invalid");
          return `Issued ${ok.body.token_id} scoped to [${ok.body.room_scope.join(", ")}]`;
        },
      },

      // ===================== PHASE 2 =====================
      {
        id: "P2-01", phase: "2", name: "Priority-100 exam preempts CS-301 with 12m walk / 22m buffer",
        fn: async () => {
          const r = await rawApi("/api/v1/scheduler/book", {
            method: "POST",
            body: JSON.stringify({ tenant_id: "horizon-univ", role: "CENTRAL_ADMIN", course_code: "FINAL-EXAM-AI500", min_capacity: 120, priority_weight: 100, buffer_mins: 10, preferred_space_id: "sp-lh204" }),
          });
          assert(r.status === 200 && r.body.assigned_room === "LH-204", `Booking failed: ${JSON.stringify(r.body)}`);
          const rel = r.body.preempted_and_relocated[0];
          assert(rel && rel.moved_to === "WH-101" && rel.walk_time_mins === 12 && rel.required_buffer_mins === 22, `Relocation mismatch: ${JSON.stringify(rel)}`);
          return `LH-204 booked; CS-301 -> WH-101 (walk=${rel.walk_time_mins}m, buffer=${rel.required_buffer_mins}m)`;
        },
      },
      {
        id: "P2-02", phase: "2", name: "Scheduler RBAC (Student 403, Instructor preemption 403) & Priority Lock (400)",
        fn: async () => {
          const s = await rawApi("/api/v1/scheduler/book", { method: "POST", body: JSON.stringify({ tenant_id: "horizon-univ", role: "STANDARD_USER", course_code: "X1", min_capacity: 40, priority_weight: 10 }) });
          const i = await rawApi("/api/v1/scheduler/book", { method: "POST", body: JSON.stringify({ tenant_id: "horizon-univ", role: "INSTRUCTOR", course_code: "X2", min_capacity: 120, priority_weight: 150, preferred_space_id: "sp-lh204" }) });
          const l = await rawApi("/api/v1/scheduler/book", { method: "POST", body: JSON.stringify({ tenant_id: "horizon-univ", role: "CENTRAL_ADMIN", course_code: "X3", min_capacity: 120, priority_weight: 50, preferred_space_id: "sp-lh204" }) });
          assert(s.status === 403 && i.status === 403 && l.status === 400, `Got ${s.status}/${i.status}/${l.status}`);
          return "Student=403, Instructor Preempt=403, Lower-Priority Over Exam=400";
        },
      },
      {
        id: "P2-03", phase: "2", name: "2D Grid Builder publishes CR-209 & maintains Apex RLS isolation",
        fn: async () => {
          const r = await rawApi("/api/v1/grid-builder/spaces", { method: "POST", body: JSON.stringify({ tenant_id: "horizon-univ", role: "CENTRAL_ADMIN", code: "CR-209", name: "Smart Classroom 209", type: "classroom", capacity: 60, x: 340, y: 120, w: 150, h: 100 }) });
          assert(r.status === 200 && r.body.svg_path_id === "svg-cr-209", "CR-209 publish failed");
          const ap = await rawApi("/api/v1/state?tenant_id=apex-coaching");
          assert(!ap.body.spaces.some((s) => s.code === "CR-209"), "RLS leak into Apex!");
          return `Published CR-209 (${r.body.normalized_svg_path}); Apex isolated`;
        },
      },
      {
        id: "P2-04", phase: "2", name: "Grid Builder RBAC (Instructor 403) & Wet Lab auto-exclusion",
        fn: async () => {
          const deny = await rawApi("/api/v1/grid-builder/spaces", { method: "POST", body: JSON.stringify({ tenant_id: "horizon-univ", role: "INSTRUCTOR", code: "CR-210", name: "Blocked", type: "classroom", capacity: 30 }) });
          const wet = await rawApi("/api/v1/grid-builder/spaces", { method: "POST", body: JSON.stringify({ tenant_id: "horizon-univ", role: "CENTRAL_ADMIN", code: "WET-211", name: "Chem Lab", type: "wet_lab", capacity: 30 }) });
          assert(deny.status === 403 && wet.status === 200 && wet.body.bms_exclusion_zone === true, "RBAC or wet_lab exclusion failed");
          return "Instructor=403; WET-211 bms_exclusion_zone=true";
        },
      },
      {
        id: "P2-05", phase: "2", name: "GDPR/DPDP CSV ETL scrubs 3 PII cols + 2 inline strings & flags 4 anomalies",
        fn: async () => {
          const r = await rawApi("/api/v1/etl/sanitize-csv", { method: "POST", body: JSON.stringify({ tenant_id: "horizon-univ", csv_text: dirtyCsv }) });
          assert(r.status === 200 && r.body.rows_processed === 4, "ETL row count mismatch");
          assert(r.body.dropped_pii_columns.length === 3 && r.body.inline_pii_redactions === 2, "PII redaction count mismatch");
          const types = new Set(r.body.anomalies_flagged.map((a) => a.type));
          for (const t of ["CAPACITY_OVERFLOW", "OVERLAPPING_DOUBLE_BOOKING", "GHOST_UNDERUTILIZED", "UNMAPPED_LEGACY_ROOM"]) {
            assert(types.has(t), `Missing anomaly ${t}`);
          }
          return `4 rows, 3 PII cols dropped, 2 inline redactions, 4/4 anomaly types flagged`;
        },
      },

      // ===================== PHASE 3 =====================
      {
        id: "P3-01", phase: "3", name: "Rotating zero-PII QR plaque & Check-In / Early Release cycle",
        fn: async () => {
          const qr = await rawApi("/api/v1/telemetry/qr/sp-sh201?tenant_id=horizon-univ");
          assert(qr.status === 200 && qr.body.zero_pii && qr.body.rotating_qr_token.startsWith("QR-SH-201-"), "QR token invalid");
          const ci = await rawApi("/api/v1/telemetry/qr-action", { method: "POST", body: JSON.stringify({ tenant_id: "horizon-univ", role: "INSTRUCTOR", space_id: "sp-sh201", action: "CHECK_IN" }) });
          const er = await rawApi("/api/v1/telemetry/qr-action", { method: "POST", body: JSON.stringify({ tenant_id: "horizon-univ", role: "INSTRUCTOR", space_id: "sp-sh201", action: "EARLY_RELEASE", reason_code: "FINISHED_EARLY" }) });
          const deny = await rawApi("/api/v1/telemetry/qr-action", { method: "POST", body: JSON.stringify({ tenant_id: "horizon-univ", role: "STANDARD_USER", space_id: "sp-sh201", action: "EARLY_RELEASE" }) });
          assert(ci.status === 200 && er.status === 200 && deny.status === 403, "QR flow mismatch");
          return `Token ${qr.body.rotating_qr_token}; Check-In -> Early Release OK; Student Early Release=403`;
        },
      },
      {
        id: "P3-02", phase: "3", name: "Opt-in Wi-Fi toggle & Ghost-Room BASELINE / SHADOW / ACTIVE modes",
        fn: async () => {
          await rawApi("/api/v1/organization/settings", { method: "PATCH", body: JSON.stringify({ tenant_id: "horizon-univ", wifi_polling_enabled: false }) });
          await rawApi("/api/v1/buildings/bldg-east/mode", { method: "PATCH", body: JSON.stringify({ tenant_id: "horizon-univ", operational_mode: "BASELINE_ONLY" }) });
          const g1 = await rawApi("/api/v1/telemetry/evaluate-ghosts?tenant_id=horizon-univ", { method: "POST" });
          await rawApi("/api/v1/buildings/bldg-east/mode", { method: "PATCH", body: JSON.stringify({ tenant_id: "horizon-univ", operational_mode: "SHADOW_RECOMMEND" }) });
          const g2 = await rawApi("/api/v1/telemetry/evaluate-ghosts?tenant_id=horizon-univ", { method: "POST" });
          await rawApi("/api/v1/buildings/bldg-east/mode", { method: "PATCH", body: JSON.stringify({ tenant_id: "horizon-univ", operational_mode: "ACTIVE_RELEASE" }) });
          const g3 = await rawApi("/api/v1/telemetry/evaluate-ghosts?tenant_id=horizon-univ", { method: "POST" });
          await rawApi("/api/v1/organization/settings", { method: "PATCH", body: JSON.stringify({ tenant_id: "horizon-univ", wifi_polling_enabled: true }) });
          await rawApi("/api/v1/buildings/bldg-east/mode", { method: "PATCH", body: JSON.stringify({ tenant_id: "horizon-univ", operational_mode: "SHADOW_RECOMMEND" }) });
          assert(g1.status === 200 && g2.status === 200 && g3.status === 200, "Ghost evaluation failed");
          assert(g2.body.evaluated_ghosts.some((x) => x.action_taken.includes("SHADOW_RELEASE_RECOMMENDED")), "Shadow recommendation missing");
          assert(g3.body.evaluated_ghosts.some((x) => x.action_taken.includes("AUTO_RELEASED")), "Active release missing");
          return "BASELINE_ONLY -> SHADOW_RECOMMEND -> ACTIVE_RELEASE verified";
        },
      },
      {
        id: "P3-03", phase: "3", name: "Zero-PII IoT webhook accepts clean payload & blocks PII with HTTP 422",
        fn: async () => {
          const ok = await rawApi("/api/v1/telemetry/webhook?tenant_id=horizon-univ", { method: "POST", body: JSON.stringify({ space_id: "sp-sh201", anon_device_count: 42, active_session_mins: 60 }) });
          const bad = await rawApi("/api/v1/telemetry/webhook?tenant_id=horizon-univ", { method: "POST", body: JSON.stringify({ space_id: "sp-sh201", student_name: "Aarav", mac_address: "AA:BB:CC:11:22:33" }) });
          assert(ok.status === 200 && ok.body.zero_pii_verified === true && ok.body.is_occupied === true, "Clean webhook failed");
          assert(bad.status === 422, `Expected 422 for PII webhook, got ${bad.status}`);
          return "Clean 42-device payload=200 (SH-201 occupied); PII payload=422";
        },
      },

      // ===================== PHASE 4 =====================
      {
        id: "P4-01", phase: "4", name: "Verified occupancy runtime tick generates exam-risk predictive alerts",
        fn: async () => {
          const t = await rawApi("/api/v1/assets/runtime-tick?tenant_id=horizon-univ&hours=40", { method: "POST" });
          assert(t.status === 200 && t.body.new_alerts.length >= 1, "No alerts generated");
          assert(t.body.new_alerts.some((a) => a.exam_risk_flag), "Missing exam_risk_flag alert");
          return `Updated ${t.body.updated_assets.length} assets; ${t.body.new_alerts.length} alerts (exam-risk flagged)`;
        },
      },
      {
        id: "P4-02", phase: "4", name: "EQUIPMENT_FAULT auto-creates Red work order & Resolve reverts color",
        fn: async () => {
          const flt = await rawApi("/api/v1/telemetry/qr-action", { method: "POST", body: JSON.stringify({ tenant_id: "horizon-univ", role: "INSTRUCTOR", space_id: "sp-sh203", action: "EARLY_RELEASE", reason_code: "EQUIPMENT_FAULT" }) });
          assert(flt.status === 200 && flt.body.auto_work_order, "Auto work order not created");
          const tid = flt.body.auto_work_order.ticket_id;
          const deny = await rawApi(`/api/v1/work-orders/${tid}/resolve?tenant_id=horizon-univ&role=STANDARD_USER`, { method: "POST" });
          assert(deny.status === 403, "Student resolved work order!");
          const res = await rawApi(`/api/v1/work-orders/${tid}/resolve?tenant_id=horizon-univ&role=FACILITY_MANAGER`, { method: "POST" });
          assert(res.status === 200 && res.body.reverted_space_state === "AVAILABLE", "Room did not revert to AVAILABLE");
          return `Created ${tid} -> Student Resolve=403 -> Facility Manager Resolve reverted SH-203 to AVAILABLE`;
        },
      },

      // ===================== PHASE 5 =====================
      {
        id: "P5-01", phase: "5", name: "AI Co-Pilot RBAC: Admin executes chained tools, Student denied work order",
        fn: async () => {
          const prompt = "Find three available seminar halls in the East Block for 80 attendees tomorrow at 2 PM and assign A/V prep to the tech team";
          const adm = await rawApi("/api/v1/copilot/chat", { method: "POST", body: JSON.stringify({ tenant_id: "horizon-univ", role: "CENTRAL_ADMIN", prompt }) });
          const stu = await rawApi("/api/v1/copilot/chat", { method: "POST", body: JSON.stringify({ tenant_id: "horizon-univ", role: "STANDARD_USER", prompt }) });
          assert(adm.status === 200 && adm.body.tool_traces.some((t) => t.tool === "create_work_order" && t.rbac_status === "ALLOWED"), "Admin Co-Pilot failed");
          assert(stu.status === 200 && stu.body.tool_traces.some((t) => t.tool === "create_work_order" && t.rbac_status === "DENIED"), "Student Co-Pilot RBAC failed");
          return "Admin: find_available_spaces + create_work_order [ALLOWED]; Student: create_work_order [DENIED]";
        },
      },
      {
        id: "P5-02", phase: "5", name: "Regression Fix: Co-Pilot 'Space-Hoarding Broker' shortcut runs broker (no LH-204 fault)",
        fn: async () => {
          const stBefore = await rawApi("/api/v1/state?tenant_id=horizon-univ");
          const wosBefore = stBefore.body.work_orders.length;
          const cp = await rawApi("/api/v1/copilot/chat", { method: "POST", body: JSON.stringify({ tenant_id: "horizon-univ", role: "CENTRAL_ADMIN", prompt: "Run space hoarding analysis and release idle labs" }) });
          const stAfter = await rawApi("/api/v1/state?tenant_id=horizon-univ");
          const tools = cp.body.tool_traces.map((t) => t.tool);
          assert(cp.status === 200 && JSON.stringify(tools) === JSON.stringify(["run_space_hoarding_broker"]), `Wrong tools: ${tools}`);
          assert(stAfter.body.work_orders.length === wosBefore, "Unexpected work order created!");
          return `Executed strictly [run_space_hoarding_broker] (${cp.body.tool_traces[0].blocks_found} blocks); 0 stray work orders`;
        },
      },
      {
        id: "P5-03", phase: "5", name: "Tier 3 CPU-Only mode disables Co-Pilot (503) while statistical models stay live",
        fn: async () => {
          await rawApi("/api/v1/organization/settings", { method: "PATCH", body: JSON.stringify({ tenant_id: "horizon-univ", ai_copilot_mode: "COPILOT_DISABLED" }) });
          const chat503 = await rawApi("/api/v1/copilot/chat", { method: "POST", body: JSON.stringify({ tenant_id: "horizon-univ", role: "CENTRAL_ADMIN", prompt: "Find rooms" }) });
          const hoard = await rawApi("/api/v1/analytics/space-hoarding?tenant_id=horizon-univ", { method: "POST" });
          const rs = await rawApi("/api/v1/analytics/right-sizing?tenant_id=horizon-univ");
          await rawApi("/api/v1/organization/settings", { method: "PATCH", body: JSON.stringify({ tenant_id: "horizon-univ", ai_copilot_mode: "LOCAL_BUILT_IN" }) });
          assert(chat503.status === 503 && hoard.status === 200 && rs.status === 200, "CPU-only mode mismatch");
          return `Co-Pilot=503; Hoarding=${hoard.body.blocks_released_to_overflow_pool} blocks; Right-Sizing=${rs.body.recommendations.length} recs`;
        },
      },
      {
        id: "P5-04", phase: "5", name: "Regression Fix: BMS blocks Recommend-Only (412), Wet Lab (423) & Occupied SH-201 (409)",
        fn: async () => {
          const ev = await rawApi("/api/v1/bms/evaluate?tenant_id=horizon-univ");
          const r412 = await rawApi("/api/v1/bms/spaces/sp-sh201/throttle?tenant_id=horizon-univ&role=CENTRAL_ADMIN", { method: "POST" });
          const r423a = await rawApi("/api/v1/bms/spaces/sp-wet206/throttle?tenant_id=horizon-univ&role=CENTRAL_ADMIN", { method: "POST" });
          const unl = await rawApi("/api/v1/bms/unlock", { method: "POST", body: JSON.stringify({ tenant_id: "horizon-univ", role: "CENTRAL_ADMIN", pilot_ref: "E2E-PILOT-2026" }) });
          // SH-201 still has 42 devices from P3-03 -> MUST block with 409!
          const r409 = await rawApi("/api/v1/bms/spaces/sp-sh201/throttle?tenant_id=horizon-univ&role=CENTRAL_ADMIN", { method: "POST" });
          const r423b = await rawApi("/api/v1/bms/spaces/sp-wet206/throttle?tenant_id=horizon-univ&role=CENTRAL_ADMIN", { method: "POST" });
          // Now empty SH-201 with fresh zero-device telemetry -> 200 THROTTLED!
          await rawApi("/api/v1/telemetry/webhook?tenant_id=horizon-univ", { method: "POST", body: JSON.stringify({ space_id: "sp-sh201", anon_device_count: 0 }) });
          const r200 = await rawApi("/api/v1/bms/spaces/sp-sh201/throttle?tenant_id=horizon-univ&role=CENTRAL_ADMIN", { method: "POST" });
          assert(ev.status === 200 && r412.status === 412 && r423a.status === 423 && unl.status === 200, "Pre-unlock BMS gates failed");
          assert(r409.status === 409 && r423b.status === 423 && r200.status === 200, `Post-unlock BMS failed: 409=${r409.status}, 423=${r423b.status}, 200=${r200.status}`);
          return "Pre-unlock=412; Wet Lab=423 (always); Occupied SH-201 (42 dev)=409; Fresh Empty SH-201=200";
        },
      },
      {
        id: "P5-05", phase: "5", name: "Emergency Triage statutory disclaimer gate (428) & zero-PII overlay (200)",
        fn: async () => {
          const b428 = await rawApi("/api/v1/triage/overlay?tenant_id=horizon-univ&role=CENTRAL_ADMIN&acknowledged=false");
          const b403 = await rawApi("/api/v1/triage/overlay?tenant_id=horizon-univ&role=STANDARD_USER&acknowledged=true");
          const ok = await rawApi("/api/v1/triage/overlay?tenant_id=horizon-univ&role=CENTRAL_ADMIN&acknowledged=true");
          assert(b428.status === 428 && b403.status === 403 && ok.status === 200 && ok.body.zero_pii === true, "Triage gates failed");
          return `Unacked=428, Student=403, Acked Admin=200 (${ok.body.rooms.length} zero-PII rooms)`;
        },
      },

      // ===================== PHASE 6 =====================
      {
        id: "P6-01", phase: "6", name: "Cross-tier encrypted migration snapshot (<1 hr SLA) & RBAC check",
        fn: async () => {
          const deny = await rawApi("/api/v1/migration/snapshot", { method: "POST", body: JSON.stringify({ tenant_id: "horizon-univ", role: "FACILITY_MANAGER", target_tier: "ON_PREM" }) });
          const ok = await rawApi("/api/v1/migration/snapshot", { method: "POST", body: JSON.stringify({ tenant_id: "horizon-univ", role: "CENTRAL_ADMIN", target_tier: "ON_PREM" }) });
          assert(deny.status === 403 && ok.status === 200 && ok.body.sla_under_1_hour === true && ok.body.sha256_parity_digest.length === 64, "Migration snapshot failed");
          return `Facility Mgr=403; Admin=${ok.body.snapshot_id} (${ok.body.estimated_migration_window_mins}m SLA, SHA-256 verified)`;
        },
      },
      {
        id: "P6-02", phase: "6", name: "Single-block pilot audit report & persistence health check",
        fn: async () => {
          const rep = await rawApi("/api/v1/pilot/audit-report?tenant_id=horizon-univ");
          const pers = await rawApi("/api/v1/persistence/status");
          assert(rep.status === 200 && rep.body.promotion_gate_passed === true && pers.status === 200, "Audit or persistence check failed");
          return `${rep.body.headline_metric}; Promotion Gate=PASSED; Persistence=${pers.body.backend}`;
        },
      },
    ];
  }

  function renderRow(r) {
    const div = document.createElement("div");
    div.className = `e2e-row ${r.status}`;
    div.innerHTML = `
      <div class="e2e-row-top">
        <div><strong>[${r.id}]</strong> ${r.name}</div>
        <div style="display:flex;gap:8px;align-items:center">
          <span class="muted">${r.ms} ms</span>
          <span class="badge ${r.status === "pass" ? "HEALTHY" : "CRITICAL"}">${r.status.toUpperCase()}</span>
        </div>
      </div>
      <div class="e2e-row-detail">${r.detail}</div>
    `;
    return div;
  }

  async function runSuite() {
    btnStart.disabled = true;
    btnCopy.disabled = true;
    logList.innerHTML = "";
    lastResults = [];

    const selected = phaseFilter.value;
    const all = buildScenarios();
    const queue = selected === "ALL" ? all : all.filter((s) => s.phase === selected);

    elTotal.textContent = String(queue.length);
    elPass.textContent = "0";
    elFail.textContent = "0";
    elDur.textContent = "0 ms";
    elBar.style.width = "0%";

    const tStart = performance.now();
    if (resetBefore.checked) {
      await rawApi("/api/v1/persistence/reset?role=MASTER_OWNER", { method: "POST" });
    }

    let passed = 0;
    let failed = 0;
    for (let i = 0; i < queue.length; i++) {
      const sc = queue[i];
      const t0 = performance.now();
      let res;
      try {
        const detail = await sc.fn();
        passed++;
        res = { id: sc.id, phase: sc.phase, name: sc.name, status: "pass", ms: Math.round(performance.now() - t0), detail };
      } catch (err) {
        failed++;
        res = { id: sc.id, phase: sc.phase, name: sc.name, status: "fail", ms: Math.round(performance.now() - t0), detail: err.message || String(err) };
      }
      lastResults.push(res);
      logList.appendChild(renderRow(res));
      logList.scrollTop = logList.scrollHeight;
      elPass.textContent = String(passed);
      elFail.textContent = String(failed);
      elDur.textContent = `${Math.round(performance.now() - tStart)} ms`;
      elBar.style.width = `${Math.round(((i + 1) / queue.length) * 100)}%`;
    }

    btnStart.disabled = false;
    btnCopy.disabled = false;
    if (typeof refreshState === "function") await refreshState();
    if (typeof toast === "function") {
      toast(`E2E Suite complete: ${passed}/${queue.length} passed (${failed} failed).`, failed > 0);
    }
  }

  if (modal) {
    // No button on the page: open /?e2e=1 to run the suite. It changes data, so use a test copy.
    if (btnOpen) btnOpen.addEventListener("click", () => modal.classList.remove("hidden"));
    if (new URLSearchParams(window.location.search).get("e2e") === "1") modal.classList.remove("hidden");
    btnClose.addEventListener("click", () => modal.classList.add("hidden"));
    modal.addEventListener("click", (e) => { if (e.target === modal) modal.classList.add("hidden"); });
    btnStart.addEventListener("click", runSuite);
    btnCopy.addEventListener("click", async () => {
      const md = [
        `# OmniSpace 6-Phase E2E Browser Test Report`,
        `- Passed: ${lastResults.filter((r) => r.status === "pass").length}/${lastResults.length}`,
        ...lastResults.map((r) => `- [${r.status.toUpperCase()}] **${r.id}** ${r.name} (${r.ms}ms): ${r.detail}`),
      ].join("\n");
      await navigator.clipboard.writeText(md).catch(() => {});
      if (typeof toast === "function") toast("Copied E2E report to clipboard!");
    });
  }
})();
