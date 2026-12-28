#!/bin/sh
# Writes requirements.lock and requirements-dev.lock again, after a change of requirements.txt or requirements-dev.txt.
# Versions stay as they are where they still fit. To take newer ones: scripts/lock_packages.sh --upgrade
# Needs uv (https://docs.astral.sh/uv). Every package gets its fingerprints, and pip refuses one that has another.
set -eu
cd "$(dirname "$0")/.."
lock() {
  from=$1 to=$2; shift 2
  uv pip compile "$from" -o "$to" --generate-hashes --universal --python-version 3.12 --no-annotate --quiet \
    --custom-compile-command "scripts/lock_packages.sh" "$@"
}
lock requirements.txt requirements.lock "$@"
lock requirements-dev.txt requirements-dev.lock -c requirements.lock "$@"
