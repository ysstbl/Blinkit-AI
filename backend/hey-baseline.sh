#!/usr/bin/env bash
set -euo pipefail

API_URL="${API_URL:-http://127.0.0.1:8000/api/blinkit-assistant}"
REQUESTS="${HEY_REQUESTS:-5}"
CONCURRENCY="${HEY_CONCURRENCY:-1}"

if ! command -v hey >/dev/null 2>&1; then
    echo "hey is not installed or is not on PATH." >&2
    echo "Install hey, then run this script again." >&2
    exit 1
fi

if [[ ! "$REQUESTS" =~ ^[1-9][0-9]*$ ]] || [[ ! "$CONCURRENCY" =~ ^[1-9][0-9]*$ ]]; then
    echo "HEY_REQUESTS and HEY_CONCURRENCY must be positive integers." >&2
    exit 1
fi

if (( CONCURRENCY > REQUESTS )); then
    echo "HEY_CONCURRENCY cannot be greater than HEY_REQUESTS." >&2
    exit 1
fi

echo "Target: $API_URL"
echo "Requests: $REQUESTS; concurrency: $CONCURRENCY"
echo "Each request may call external AI services."

hey \
    -n "$REQUESTS" \
    -c "$CONCURRENCY" \
    -m POST \
    -H "Content-Type: application/json" \
    -d '{"prompt":"Is paneer available?"}' \
    "$API_URL"
