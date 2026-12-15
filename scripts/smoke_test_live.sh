#!/usr/bin/env bash
set -euo pipefail

BASE="${1:-https://omnispace-os.onrender.com}"
echo "Running OmniSpace backend API guard checks against: $BASE"
echo ""

# 1. Health & Persistence (expect 200)
curl -s -o /dev/null -w "Health (expect 200):               %{http_code}\n" "$BASE/api/health"
curl -s -o /dev/null -w "Persistence (expect 200):          %{http_code}\n" "$BASE/api/v1/persistence/status"

# 2. Zero-Visibility Privacy Firewall: Master Owner blocked from Org Workspace & Vault (expect 403)
curl -s -o /dev/null -w "Owner->OrgWorkspace (expect 403):  %{http_code}\n" \
  "$BASE/api/v1/governance/org/horizon-univ/workspace?tenant_id=horizon-univ&role=MASTER_OWNER"
curl -s -o /dev/null -w "Owner->OrgVault (expect 403):      %{http_code}\n" \
  "$BASE/api/v1/vault/horizon-univ/status?tenant_id=horizon-univ&role=MASTER_OWNER"

# 3. Cross-Org Isolation: horizon-univ Admin blocked from apex-coaching (expect 403)
curl -s -o /dev/null -w "CrossOrg (expect 403):             %{http_code}\n" \
  "$BASE/api/v1/governance/org/apex-coaching/workspace?tenant_id=horizon-univ&role=CENTRAL_ADMIN"

# 4. Zero-PII IoT Webhook Rejection (expect 422)
curl -s -o /dev/null -w "Webhook PII (expect 422):          %{http_code}\n" -X POST \
  -H "Content-Type: application/json" \
  -d '{"space_id":"sp-sh201","student_name":"Test","mac_address":"AA:BB:CC:11:22:33"}' \
  "$BASE/api/v1/telemetry/webhook?tenant_id=horizon-univ"

# 5. Hard BMS Exclusion Lock on Wet Lab (expect 423)
curl -s -o /dev/null -w "WetLab BMS Lock (expect 423):      %{http_code}\n" -X POST \
  "$BASE/api/v1/bms/spaces/sp-wet206/throttle?tenant_id=horizon-univ&role=CENTRAL_ADMIN"

# 6. Statutory Emergency Triage Gate without Disclaimer (expect 428)
curl -s -o /dev/null -w "Triage Unack (expect 428):         %{http_code}\n" \
  "$BASE/api/v1/triage/overlay?tenant_id=horizon-univ&role=CENTRAL_ADMIN&acknowledged=false"

# 7. Vertical Blueprints & Kiosk Status (expect 200)
curl -s -o /dev/null -w "Verticals (expect 200):            %{http_code}\n" "$BASE/api/v1/vertical-blueprints"
curl -s -o /dev/null -w "Kiosk Status (expect 200):         %{http_code}\n" "$BASE/api/v1/kiosk/horizon-univ/sp-lh204/status"
