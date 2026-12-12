#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
port="${RESEARCH_PORT:-8765}"

if [[ ! -x .venv/bin/python ]]; then
  python3 -m venv .venv
fi
if [[ ! -f .venv/research-requirements ]] || ! cmp -s backend/requirements.txt .venv/research-requirements; then
  .venv/bin/python -m pip install -r backend/requirements.txt
  cp backend/requirements.txt .venv/research-requirements
fi
if [[ ! -f frontend/node_modules/.research-lock ]] || ! cmp -s frontend/package-lock.json frontend/node_modules/.research-lock; then
  (cd frontend && npm ci --no-audit --no-fund)
  cp frontend/package-lock.json frontend/node_modules/.research-lock
fi
(cd frontend && npm run build)
printf '\nResearch Library is available at http://127.0.0.1:%s\n\n' "$port"
exec .venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port "$port" --no-proxy-headers
