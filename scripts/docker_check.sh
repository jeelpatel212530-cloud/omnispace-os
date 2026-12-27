#!/bin/bash
# Builds and starts OmniSpace in Docker, on this computer alone, the way a server does it: the image, the shared service (Render),
# the on-premise stack and the own-cloud stack, each with an empty database, made-up settings and HTTPS. Nothing is published,
# no real password is used, and everything it starts is removed at the end.
#
#   bash scripts/docker_check.sh [file for the result]
#
# It takes the newest commit, not files that are not saved in git yet. The first time takes 5 to 15 minutes (it loads about 1.5 GB).
set -u
export PATH="$PATH:/usr/local/bin:/opt/homebrew/bin:$HOME/.docker/bin:/Applications/Docker.app/Contents/Resources/bin"
cd "$(dirname "$0")/.." || exit 1
result=${1:-/dev/null}
work=$(mktemp -d /tmp/omnispace-check.XXXXXX)
app=$work/app
name=omnispace-check
failed=0
python=$PWD/.venv/bin/python
[ -x "$python" ] || python=python3
mkdir -p "$app" "$work/backups" && chmod 777 "$work/backups"
: > "$result"

say() { echo "$*" | tee -a "$result"; }
ok() { say "ok      $*"; }
bad() { say "FAILED  $*"; failed=1; }
quoted() { tail -n "${2:-25}" "$1" | sed 's/^/        | /' | tee -a "$result"; }

onprem() { docker compose -p "$name" --env-file "$work/onprem.env" -f "$app/docker-compose.onprem.yml" -f "$work/onprem.yml" "$@"; }
owncloud() { docker compose -p "$name-cloud" --env-file "$app/deploy/own-cloud/.env" -f "$app/deploy/own-cloud/docker-compose.yml" -f "$work/cloud.yml" "$@"; }

tidy() {
  {
    docker rm -f "$name-image" "$name-saas"
    [ -f "$app/deploy/own-cloud/.env" ] && owncloud down -v --remove-orphans --timeout 5
    [ -f "$work/onprem.env" ] && onprem --profile llm down -v --remove-orphans --timeout 5
    docker image rm "$name:here" "$name:render" "$name-omnispace" "$name-omnispace-scheduler" "$name-cloud-omnispace"
  } > /dev/null 2>&1
  rm -rf "$work" 2> /dev/null
}
trap tidy EXIT
trap 'exit 130' INT TERM

# Asks inside a container, so that no port of this computer is needed: path, expected status, a word that must be in the answer
ask() {
  docker exec "$1" python3 -c '
import sys, urllib.error, urllib.request
path, status, word = sys.argv[1], int(sys.argv[2]), sys.argv[3]
class Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args): return None
try:
    answer = urllib.request.build_opener(Stay).open("http://localhost:8000" + path, timeout=10)
except urllib.error.HTTPError as error:
    answer = error
except Exception as error:
    sys.exit(f"no answer: {error}")
text = answer.read().decode("utf-8", "replace")
if answer.status != status or word not in text:
    sys.exit(f"{answer.status} instead of {status}: {text[:300]}")
if path == "/health/ready":
    print(text)
' "$2" "$3" "${4:-}" 2>&1
}

check() { # container, what it is about, path, status, word
  local said
  if said=$(ask "$1" "$3" "$4" "${5:-}"); then ok "$2"; else bad "$2: $said"; fi
}

wait_for() { # container, seconds
  local left=$2
  while [ $((left -= 1)) -ge 0 ]; do
    ask "$1" /health/live 200 alive > /dev/null 2>&1 && return 0
    [ "$(docker inspect -f '{{.State.Status}}' "$1" 2> /dev/null)" = exited ] && return 1
    sleep 1
  done
  return 1
}

look_at() { # container, name: what every way of running it must do
  local ready
  check "$1" "$2: the page to sign in" / 200 OmniSpace
  check "$1" "$2: the program of the page" /static/app.js 200
  check "$1" "$2: data without signing in is refused" "/api/v1/state?tenant_id=horizon-univ" 401
  check "$1" "$2: the door to the test sign-in does not exist" /test-login 404
  if ready=$(ask "$1" /health/ready 200 '"db_ok":true'); then
    ok "$2: the database answers"
    say "        what it still asks for: $(echo "$ready" | "$python" -c 'import json, sys; print("; ".join(json.load(sys.stdin)["problems"]) or "nothing")' 2> /dev/null || echo "$ready" | cut -c1-600)"
  else bad "$2: the database: $ready"; fi
  if [ "$(docker exec "$1" id -u)" = 10001 ]; then ok "$2: runs as a user without rights"; else bad "$2: runs as $(docker exec "$1" id -un)"; fi
  docker logs "$1" > "$work/log.txt" 2>&1
  if grep -q "Traceback\|\"level\":\"ERROR\"\|\"level\":\"CRITICAL\"" "$work/log.txt"; then bad "$2: errors in its log"; grep -A12 "Traceback\|\"level\":\"ERROR\"\|\"level\":\"CRITICAL\"" "$work/log.txt" > "$work/errors.txt"; quoted "$work/errors.txt" 30; else ok "$2: no error in its log"; fi
}

https() { # port, name
  local said
  said=$(curl -ks --max-time 20 -o /dev/null -w '%{http_code}' "https://localhost:$1/health/live")
  if [ "$said" = 200 ]; then ok "$2: opens over https"; else bad "$2: over https: $said"; fi
  said=$(curl -s --max-time 20 -o /dev/null -w '%{http_code}' "http://localhost:$(($1 + 1))/")
  if [ "$said" = 308 ] || [ "$said" = 301 ]; then ok "$2: sends http on to https"; else bad "$2: over http: $said"; fi
}

secret() { openssl rand -hex 32; }

# ---- is Docker there ----------------------------------------------------------------
say "Docker check of $(git log -1 --format='%h %s' | cut -c1-90), $(date '+%d %b %Y %H:%M')"
if ! docker info > "$work/info.txt" 2>&1; then
  bad "Docker does not answer. Please start Docker Desktop, wait until it says that it is running, and run this again."
  quoted "$work/info.txt" 3
  exit 1
fi
say "        $(docker version --format 'Docker {{.Server.Version}} on {{.Server.Os}}/{{.Server.Arch}}'), $(docker compose version | head -1)"
git archive HEAD | tar -xf - -C "$app"

# ---- 1. the image -------------------------------------------------------------------
started=$(date +%s)
if docker build --progress=plain -t "$name:here" "$app" > "$work/build.txt" 2>&1; then
  ok "image: built in $(($(date +%s) - started)) seconds, $(($(docker image inspect -f '{{.Size}}' "$name:here") / 1000000)) MB"
else
  bad "image: it cannot be built"; quoted "$work/build.txt" 40
  exit 1
fi
found=$(docker run --rm --entrypoint sh "$name:here" -c 'find / -xdev \( -name ".env*" -o -name "*.db" -o -name "client_secret*" -o -name ".git" -o -name "tests" -path "/app/*" \) -not -path "/proc/*" -not -path "/usr/*" 2> /dev/null')
if [ -z "$found" ]; then ok "image: holds no settings, database or git history"; else bad "image: holds $found"; fi
docker run -d --name "$name-image" -e DEPLOY_MODE=saas -e REQUIRE_AUTH=true -e JWT_SECRET="$(secret)" -e CONNECTOR_API_KEY="$(secret)" "$name:here" > /dev/null
if wait_for "$name-image" 60; then ok "image: starts"; else bad "image: does not start"; docker logs "$name-image" > "$work/log.txt" 2>&1; quoted "$work/log.txt"; fi
docker rm -f "$name-image" > /dev/null 2>&1

# Render has other processors than a new Mac.
if [ "$(docker version --format '{{.Server.Arch}}')" != amd64 ]; then
  if docker build --progress=plain --platform linux/amd64 -t "$name:render" "$app" > "$work/build.txt" 2>&1; then ok "image: can also be built for the processors of Render"
  else bad "image: cannot be built for the processors of Render"; quoted "$work/build.txt"; fi
fi

# ---- 2. the on-premise stack --------------------------------------------------------
cat > "$work/onprem.env" <<END
POSTGRES_PASSWORD=$(secret)
OMNISPACE_DB_PASSWORD=$(secret)
JWT_SECRET=$(secret)
CONNECTOR_API_KEY=$(secret)
DATA_ENCRYPTION_SECRET=$(secret)
BACKUP_KEY=$(secret)
BACKUP_HOST_DIR=$work/backups
ADMIN_EMAILS=admin@test.invalid
OMNISPACE_DOMAIN=localhost
END
cat > "$work/onprem.yml" <<END
services:
  postgres: {container_name: $name-postgres}
  postgres-setup: {container_name: $name-postgres-setup}
  omnispace: {container_name: $name-onprem}
  omnispace-scheduler: {container_name: $name-scheduler}
  caddy:
    container_name: $name-proxy
    ports: !override ["127.0.0.1:18443:443", "127.0.0.1:18444:80"]
END
if onprem up -d --build > "$work/up.txt" 2>&1 && wait_for "$name-onprem" 90; then
  ok "own server: database, app, background jobs and web server start"
  look_at "$name-onprem" "own server"
  https 18443 "own server"
  sleep 5
  if onprem exec -T omnispace-scheduler python scripts/verify_restore_drill.py > "$work/drill.txt" 2>&1 && grep -q PASSED "$work/drill.txt"; then ok "own server: a backup can be made and put back"
  else bad "own server: backup and restore"; quoted "$work/drill.txt"; fi
  if onprem exec -T omnispace-scheduler sh -c 'touch /backups/try && rm /backups/try' > "$work/drill.txt" 2>&1; then ok "own server: the folder for backups can be written to"; else bad "own server: the folder for backups"; quoted "$work/drill.txt" 5; fi
  before=$(docker exec "$name-postgres" psql -U postgres -d omnispace -Atc "SELECT count(*) FROM omnispace_records" 2>&1)
  onprem restart > "$work/up.txt" 2>&1
  if wait_for "$name-onprem" 90 && [ "$before" = "$(docker exec "$name-postgres" psql -U postgres -d omnispace -Atc "SELECT count(*) FROM omnispace_records" 2>&1)" ]; then ok "own server: after a restart everything is still there ($before records)"
  else bad "own server: after a restart"; quoted "$work/up.txt"; fi
  # The language model, only if a volume that already holds one is named, because loading one takes gigabytes: LLM_VOLUME=... LLM_MODEL=...
  if [ -n "${LLM_VOLUME:-}" ]; then
    printf 'LOCAL_LLM_URL=http://llm:11434/v1\nLOCAL_LLM_MODEL=%s\n' "$LLM_MODEL" >> "$work/onprem.env"
    printf 'volumes:\n  omnispace_llm_models: {name: %s, external: true}\n' "$LLM_VOLUME" >> "$work/onprem.yml"
    sed -i.old "s/^services:/services:\n  llm: {container_name: $name-llm}/" "$work/onprem.yml"
    if onprem --profile llm up -d > "$work/up.txt" 2>&1 && wait_for "$name-onprem" 90 && docker exec "$name-onprem" python3 -c '
from backend.local_llm import LocalModel
said = LocalModel.from_env().chat([{"role": "user", "content": "Answer with the one word: ready"}])["content"]
print(said); assert "ready" in said.lower()' > "$work/llm.txt" 2>&1; then ok "own server: the language model answers the app"; else bad "own server: the language model"; quoted "$work/up.txt" 8; quoted "$work/llm.txt" 8; fi
    if docker exec "$name-llm" ollama pull no-such-model:1b > "$work/llm.txt" 2>&1 || ! grep -qi "lookup\|dial\|network\|resolve" "$work/llm.txt"; then bad "own server: the language model can reach the internet"; quoted "$work/llm.txt" 4; else ok "own server: the language model cannot reach the internet"; fi
    onprem --profile llm stop llm > /dev/null 2>&1
  fi
  onprem stop omnispace omnispace-scheduler caddy > /dev/null 2>&1

  # ---- 3. the shared service, as on Render: one container, a database from elsewhere ----
  docker exec "$name-postgres" psql -U postgres -qc "CREATE DATABASE shared OWNER omnispace_app" -c "CREATE DATABASE cloud OWNER omnispace_app" > "$work/db.txt" 2>&1 || quoted "$work/db.txt"
  address="postgresql://omnispace_app:$(sed -n 's/^OMNISPACE_DB_PASSWORD=//p' "$work/onprem.env")@$name-postgres:5432"
  docker run -d --name "$name-saas" --network "${name}_omnispace_internal" -e DEPLOY_MODE=saas -e DEPLOYMENT_MODE=SAAS -e REQUIRE_AUTH=true -e PORT=8000 -e TRUSTED_PROXY_HOPS=1 \
    -e DATABASE_URL="$address/shared" -e JWT_SECRET="$(secret)" -e CONNECTOR_API_KEY="$(secret)" -e DATA_ENCRYPTION_SECRET="$(secret)" -e BACKUP_KEY="$(secret)" \
    -e MASTER_OWNER_EMAIL=owner@test.invalid -e ADMIN_EMAILS=owner@test.invalid -e DB_POOL_MIN_SIZE=2 -e DB_POOL_MAX_SIZE=12 "$name:here" > /dev/null
  if wait_for "$name-saas" 90; then ok "shared service: starts on an empty database"; look_at "$name-saas" "shared service"
  else bad "shared service: does not start"; docker logs "$name-saas" > "$work/log.txt" 2>&1; quoted "$work/log.txt" 40; fi
  docker rm -f "$name-saas" > /dev/null 2>&1

  # ---- 4. an institution's own cloud ----------------------------------------------------
  printf '%s\n' localhost "$address/cloud" admin@test.invalid "" "" | "$python" "$app/scripts/new_server.py" > "$work/new.txt" 2>&1
  cat > "$work/cloud.yml" <<END
services:
  omnispace: {container_name: $name-cloud, networks: [inside, database]}
  caddy: {container_name: $name-cloud-proxy, ports: !override ["127.0.0.1:18445:443", "127.0.0.1:18446:80"]}
networks:
  database: {name: ${name}_omnispace_internal, external: true}
END
  if owncloud up -d --build > "$work/up.txt" 2>&1 && wait_for "$name-cloud" 90; then
    ok "own cloud: starts with the settings that new_server.py made"
    look_at "$name-cloud" "own cloud"
    https 18445 "own cloud"
  else bad "own cloud: does not start"; quoted "$work/new.txt" 5; quoted "$work/up.txt"; docker logs "$name-cloud" > "$work/log.txt" 2>&1; quoted "$work/log.txt"; fi
else
  bad "own server: does not start"; quoted "$work/up.txt" 12
  for part in postgres postgres-setup onprem scheduler proxy; do
    docker logs "$name-$part" > "$work/log.txt" 2>&1
    say "        $part: $(docker inspect -f '{{.State.Status}}, exit code {{.State.ExitCode}}' "$name-$part" 2>&1)"; quoted "$work/log.txt" 15
  done
fi

# ---- 5. the images of the optional parts ----------------------------------------------
for image in $(sed -n 's/^ *image: *//p' "$app/docker-compose.onprem.yml" | sort -u); do
  if docker manifest inspect "$image" > "$work/image.txt" 2>&1; then ok "exists: ${image%%@*}"; else bad "does not exist: $image"; quoted "$work/image.txt" 3; fi
done

if [ "$failed" = 0 ]; then say "ALL GOOD"; else say "NOT GOOD: see the lines with FAILED"; fi
exit "$failed"
