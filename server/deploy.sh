#!/bin/bash
# Copy the project to a server over SSH, build, run the tests inside the image, then (re)start it.
# Usage: server/deploy.sh [ssh-host]   (default: $REFGROVE_HOST or "my-server")
set -euo pipefail
cd "$(dirname "$0")/.."
HOST="${1:-${REFGROVE_HOST:-my-server}}"
DIR="${REFGROVE_DIR:-Desktop/refgrove}"
# storage/ holds the papers themselves: it lives only on the server and is never synced or deleted from here.
rsync -az --delete --exclude /storage/ --exclude .git --exclude '.venv*' --exclude __pycache__ --exclude '*.egg-info' \
  --exclude .pytest_cache --exclude server/.env --exclude android/ --exclude site/ --exclude brand/ \
  --exclude docs/ --exclude dist/ --exclude tools/ --exclude node_modules/ ./ "$HOST:$DIR/"
ssh "$HOST" bash -s -- "$DIR" "${REFGROVE_PORT:-8960}" <<'REMOTE'
set -euo pipefail
cd ~/"$1/server"; PORT="$2"
if [ -f .env ]; then set -a; . ./.env; set +a; fi
mkdir -p "${REFGROVE_STORAGE:-../storage}"          # made by you, so that Docker doesn't make it as root
docker compose build -q
if ! docker run --rm --network none --entrypoint python refgrove-api -m pytest -q -p no:cacheprovider /src/tests > /tmp/refgrove-tests.log 2>&1; then
  tail -15 /tmp/refgrove-tests.log; echo "Tests failed, not restarting. See /tmp/refgrove-tests.log on the server."; exit 1
fi
tail -1 /tmp/refgrove-tests.log
docker compose up -d 2>&1 | tail -1
want=$(docker image inspect -f '{{.Id}}' refgrove-api); got=$(docker inspect -f '{{.Image}}' refgrove-api-1)
[ "$want" = "$got" ] || { echo "The running container isn't the new build."; exit 1; }
for _ in $(seq 1 20); do
  h=$(curl -fsS -m 3 "http://127.0.0.1:$PORT/api/v1/health" 2>/dev/null || true)
  case "$h" in *refgrove*) echo "$h"; exit 0;; esac
  sleep 2
done
echo "Refgrove isn't answering on port $PORT (got: $h). See: docker logs refgrove-api-1"; exit 1
REMOTE
