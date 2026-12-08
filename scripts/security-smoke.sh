#!/usr/bin/env bash
# T6.16: Security smoke check for RF-34 deployment hardening.
# Usage: ./scripts/security-smoke.sh https://your-deployment.example
set -euo pipefail

BASE_URL="${1:?Usage: $0 <BASE_URL>}"
BASE_URL="${BASE_URL%/}"
FAIL=0

check() {
  local label="$1"
  local ok="$2"
  if [[ "$ok" == "1" ]]; then
    echo "PASS: $label"
  else
    echo "FAIL: $label" >&2
    FAIL=1
  fi
}

# 1. Foreign Origin must not be echoed in Access-Control-Allow-Origin (AC-34.1)
CORS_HEADERS="$(curl -sSI -H "Origin: https://evil.example" "$BASE_URL/version" || true)"
if echo "$CORS_HEADERS" | grep -qi "access-control-allow-origin:.*evil\.example"; then
  check "Foreign CORS origin rejected" 0
else
  check "Foreign CORS origin rejected" 1
fi

# 2. Required security headers on /version (AC-34.2)
API_HEADERS="$(curl -sSI "$BASE_URL/version" || true)"
for header in "content-security-policy:" "x-content-type-options: nosniff" "referrer-policy: no-referrer" "permissions-policy:"; do
  if echo "$API_HEADERS" | grep -qi "$header"; then
    check "API header present ($header)" 1
  else
    check "API header present ($header)" 0
  fi
done

# 3. Emergency page reachable (invariant 4)
URGENT_STATUS="$(curl -sS -o /dev/null -w "%{http_code}" "$BASE_URL/urgent.html" || echo 000)"
check "Emergency page returns 200 (got $URGENT_STATUS)" "$([[ "$URGENT_STATUS" == "200" ]] && echo 1 || echo 0)"

# 4. API docs hidden in non-local environments (AC-34.4)
if [[ "${ALLOW_PUBLIC_DOCS:-0}" != "1" ]]; then
  DOCS_STATUS="$(curl -sS -o /dev/null -w "%{http_code}" "$BASE_URL/api/docs" || echo 000)"
  OPENAPI_STATUS="$(curl -sS -o /dev/null -w "%{http_code}" "$BASE_URL/api/openapi.json" || echo 000)"
  check "/api/docs returns 404 (got $DOCS_STATUS)" "$([[ "$DOCS_STATUS" == "404" ]] && echo 1 || echo 0)"
  check "/api/openapi.json returns 404 (got $OPENAPI_STATUS)" "$([[ "$OPENAPI_STATUS" == "404" ]] && echo 1 || echo 0)"
fi

exit "$FAIL"
