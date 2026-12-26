#!/usr/bin/env bash
set -euo pipefail

fail() {
  printf '::error::%s\n' "$1" >&2
  exit 1
}

[[ -n "${CLOUD_DB_CA_CERT:-}" ]] || fail 'Missing CLOUD_DB_CA_CERT.'
for name in TRADEPILOT_POSTGRES_HOST TRADEPILOT_POSTGRES_PORT \
  TRADEPILOT_POSTGRES_DATABASE TRADEPILOT_POSTGRES_USER TRADEPILOT_POSTGRES_PASSWORD; do
  [[ "${!name:-}" =~ [^[:space:]] ]] || fail "Missing $name."
done

port=$TRADEPILOT_POSTGRES_PORT
[[ "$port" =~ ^[0-9]{1,5}$ ]] && (( 10#$port >= 1 && 10#$port <= 65535 )) ||
  fail 'Invalid PostgreSQL port.'
[[ "${TRADEPILOT_POSTGRES_SSLMODE:-}" == verify-full ]] || fail 'PostgreSQL requires verify-full.'
# Count characters the same way as the API Settings password validator.
python3 -c 'import os, sys; sys.exit(len(os.environ["TRADEPILOT_POSTGRES_PASSWORD"]) < 20)' ||
  fail 'PostgreSQL worker password must contain at least 20 characters.'

umask 077
cert=$(mktemp "${RUNNER_TEMP:?}/tradepilot-db-ca.XXXXXXXX.pem")
trap 'rm -f -- "$cert"' EXIT
printf '%s\n' "$CLOUD_DB_CA_CERT" | tr -d '\r' > "$cert"
# Accept a single PEM certificate with no keys or trailing payload.
awk '
  BEGIN { state = 0 }
  /^-----BEGIN CERTIFICATE-----$/ && state == 0 { state = 1; next }
  /^-----END CERTIFICATE-----$/ && state == 1 { state = 2; next }
  /^[A-Za-z0-9+\/=]+$/ && state == 1 { next }
  /^[[:space:]]*$/ && state != 1 { next }
  { exit 1 }
  END { if (state != 2) exit 1 }
' "$cert" && openssl x509 -in "$cert" -noout -checkend 0 >/dev/null 2>&1 &&
  openssl x509 -in "$cert" -noout -ext basicConstraints 2>/dev/null | grep -q 'CA:TRUE' ||
  fail 'CLOUD_DB_CA_CERT must contain one valid, unexpired CA certificate PEM.'
printf 'TRADEPILOT_POSTGRES_SSLROOTCERT=%s\n' "$cert" >> "${GITHUB_ENV:?}"
trap - EXIT
