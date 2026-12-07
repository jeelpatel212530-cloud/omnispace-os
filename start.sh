#!/bin/bash
cd "$(dirname "$0")"
echo "Starting OmniSpace OS at http://localhost:8000 ..."
./.venv/bin/python -m uvicorn backend.main:app --reload --port 8000
