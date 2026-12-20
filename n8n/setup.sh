#!/bin/sh
# One-shot: imports credentials and the workflow into n8n's data volume, then
# publishes the workflow. Skipped after the first run so UI edits are kept;
# set N8N_FORCE_REIMPORT=true to import again.
set -eu

marker=/home/node/.n8n/.lead-demo-imported
if [ -f "$marker" ] && [ "${N8N_FORCE_REIMPORT:-false}" != "true" ]; then
  echo "Workflow already imported; skipping."
  exit 0
fi

# n8n 3.x creates its data encryption key on the first server start, and the
# import commands need it. Start the server once and stop it when fully started.
# /healthz answers before startup finishes, so wait for the editor log line.
startlog=$(mktemp)
n8n start >"$startlog" 2>&1 &
server=$!
tries=0
until grep -q "Editor is now accessible" "$startlog"; do
  tries=$((tries + 1))
  if [ "$tries" -gt 300 ] || ! kill -0 "$server" 2>/dev/null; then
    cat "$startlog" >&2
    echo "n8n did not finish starting during setup" >&2
    exit 1
  fi
  sleep 1
done
kill "$server"
wait "$server" || true
rm -f "$startlog"

creds=$(mktemp)
workflow=$(mktemp)
trap 'rm -f "$creds" "$workflow"' EXIT
node /setup/setup.js "$creds" "$workflow"

n8n import:credentials --input="$creds"
n8n import:workflow --input="$workflow"
n8n publish:workflow --id=LeadScoringDemo1

touch "$marker"
echo "Imported and published the lead workflow."
