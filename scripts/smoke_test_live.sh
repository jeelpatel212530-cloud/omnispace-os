#!/usr/bin/env bash
# Checks a deployed OmniSpace from the outside, without signing in.
# Anything that could show private data must answer 401.
set -euo pipefail

BASE="${1:?Usage: smoke_test_live.sh https://your-site.example}"
failed=0

check() { # name, expected status, curl arguments...
  local name="$1" expected="$2"; shift 2
  local got
  got=$(curl -s -o /dev/null -w "%{http_code}" "$@")
  if [ "$got" = "$expected" ]; then echo "ok    $name ($got)"; else echo "FAIL  $name: expected $expected, got $got"; failed=1; fi
}

check "Health page"            200 "$BASE/api/health"
check "Ready to serve"         200 "$BASE/health/ready"
check "Campus data"            401 "$BASE/api/v1/state?tenant_id=horizon-univ"
check "Gate passes"            401 "$BASE/api/v1/gatepasses/horizon-univ"
check "Staff roster"           401 "$BASE/api/v1/sla/horizon-univ/roster"
check "3D floor plan"          401 "$BASE/api/v1/spatial/horizon-univ/scene-3d"
check "Live event stream"      401 --max-time 10 "$BASE/api/v1/stream/horizon-univ"
check "Kiosk without a token"  401 "$BASE/api/v1/kiosk/horizon-univ/sp-lh204/status"
check "Data reset"             401 -X POST "$BASE/api/v1/persistence/reset"
check "Sensor without a key"   401 -X POST -H "Content-Type: application/json" \
  -d '{"space_id":"sp-sh201","anon_device_count":1}' "$BASE/api/v1/telemetry/webhook?tenant_id=horizon-univ"

exit "$failed"
