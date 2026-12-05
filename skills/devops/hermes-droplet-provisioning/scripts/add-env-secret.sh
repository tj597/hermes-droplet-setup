#!/usr/bin/env bash
# Add or replace KEY=VALUE lines in a Hermes .env without ever putting the secret
# into shell history, a chat message, or argv. The value is read with a hidden prompt.
#
# Usage:  bash add-env-secret.sh KEY_NAME [ENV_FILE]
# Run it over an interactive SSH session (`ssh -t`) so the hidden prompt works.
set -euo pipefail

KEY_NAME="${1:?usage: add-env-secret.sh KEY_NAME [env_file]}"
ENV_FILE="${2:-$HOME/.hermes/.env}"

case "$KEY_NAME" in
  *[!A-Z0-9_]*) echo "invalid key name: $KEY_NAME" >&2; exit 2 ;;
esac

read -r -s -p "Paste value for $KEY_NAME (hidden): " VALUE; echo
[ -n "$VALUE" ] || { echo "empty value, aborting" >&2; exit 2; }

# Env files are parsed plainly; reject anything that would corrupt quoting.
# Note: a quoted pattern like *'\\'* matches TWO literal backslashes (quoted
# pattern parts match as-is), so the single-backslash pattern is built from a
# variable instead.
BS='\'
if [[ "$VALUE" == *" "* || "$VALUE" == *'"'* || "$VALUE" == *"'"* || "$VALUE" == *"$BS"* ]]; then
  echo "value must not contain spaces, quotes, or backslashes" >&2
  exit 2
fi

mkdir -p "$(dirname "$ENV_FILE")"
touch "$ENV_FILE"
chmod 600 "$ENV_FILE"
cp -a "$ENV_FILE" "$ENV_FILE.bak.$(date +%Y%m%d-%H%M%S)"

TMP="$(mktemp "$(dirname "$ENV_FILE")/.env.XXXXXX")"
trap 'rm -f "$TMP"' EXIT
grep -v "^${KEY_NAME}=" "$ENV_FILE" > "$TMP" || true
printf '%s=%s\n' "$KEY_NAME" "$VALUE" >> "$TMP"
chmod 600 "$TMP"
mv -f "$TMP" "$ENV_FILE"
trap - EXIT

echo "wrote $KEY_NAME to $ENV_FILE"
