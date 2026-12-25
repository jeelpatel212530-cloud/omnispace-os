#!/bin/bash
cd "$(dirname "$0")"
# Local development only: login is off and demo data is loaded. Never use this script on a server.
export OMNISPACE_DEV_MODE="${OMNISPACE_DEV_MODE:-true}"
echo "Starting OmniSpace OS at http://localhost:8000 ..."
./.venv/bin/python -m uvicorn backend.main:app --reload --port 8000
