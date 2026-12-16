#!/usr/bin/env bash
set -euo pipefail

# GoFind AI Assistant — Zero-Friction 1-Command Launcher
# Usage:
#   ./run.sh                         # Starts via Docker (auto-picks free port 8000 or 8080)
#   GEMINI_API_KEY=... ./run.sh      # Starts LIVE with Gemini (RAM-only, never written to disk)
#   OPENAI_API_KEY=sk-... ./run.sh   # Starts LIVE with OpenAI (RAM-only)
#   ./run.sh --port 8080             # Explicit port
#   ./run.sh --test                  # Build, start, and run full pytest suite in container

PORT="${PORT:-8000}"
RUN_TESTS=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --port|-p)
      PORT="$2"
      shift 2
      ;;
    --test|-t)
      RUN_TESTS=1
      shift
      ;;
    --help|-h)
      sed -n '3,10p' "$0"
      exit 0
      ;;
    *)
      echo "Unknown option: $1 (use --help)" >&2
      exit 1
      ;;
  esac
done

port_in_use() {
  if command -v lsof >/dev/null 2>&1; then
    lsof -iTCP:"$1" -sTCP:LISTEN >/dev/null 2>&1
  else
    return 1
  fi
}

if ! command -v docker >/dev/null 2>&1; then
  echo "Docker is not installed. Please install Docker Desktop / Colima or see README.md for local Python+Node launch." >&2
  exit 1
fi

# Auto-pick 8080 if default 8000 is already occupied by another service
if [[ "$PORT" == "8000" ]] && port_in_use 8000; then
  if ! docker ps --format '{{.Names}} {{.Ports}}' | grep -q 'gofind.*8000->8000'; then
    echo "[GoFind] Port 8000 is in use by another process — switching cleanly to port 8080."
    PORT=8080
  fi
fi

echo "[GoFind] Building and starting container on http://localhost:${PORT} ..."
PORT="$PORT" docker compose up -d --build --wait

if [[ "$RUN_TESTS" == "1" ]]; then
  echo "[GoFind] Running full automated test suite inside container..."
  docker compose run --rm app pytest -q
fi

HEALTH_JSON="$(curl -fsS "http://localhost:${PORT}/api/health")"
MODE="$(echo "$HEALTH_JSON" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d['llm']['mode'].upper(), d['llm'].get('model') or 'mock')" 2>/dev/null || echo "OK")"

echo ""
echo "=============================================================="
echo "  GoFind AI Assistant is ready!"
echo "  URL   : http://localhost:${PORT}"
echo "  Mode  : ${MODE}"
echo "  BYOK  : Click 'Kết nối nhanh API Key' in UI, or pass env var"
echo "=============================================================="
