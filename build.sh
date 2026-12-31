#!/bin/sh
# Package the app and install it on the Bar. The Bar's address is $1, or "bar"
# in the hook config if there is one, or 10.0.4.20 (USB).
set -eu
cd "$(dirname "$0")"
config=$HOME/.config/agent-tallybar/config.json
bar=${1:-$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("bar", "10.0.4.20"))' "$config" 2>/dev/null || echo 10.0.4.20)}
out=$(mktemp -d)
trap 'rm -rf "$out"' EXIT
cp -r app "$out/app.local.agent_tallybar"
python3 anims.py "$out/app.local.agent_tallybar"
tar -czf "$out/app.tgz" -C "$out" app.local.agent_tallybar
# The running app holds its animation files open, which makes install fail and
# leaves the app half removed. Quit it first.
curl -sS -m 10 -o /dev/null -X POST "http://$bar/api/apps/quit" || true
curl -sS -m 10 -o /dev/null -X DELETE "http://$bar/api/display/draw?application_name=app.local.agent_tallybar" || true
sleep 1
staged=$(curl -sS -m 30 -H 'Content-Type: application/octet-stream' --data-binary "@$out/app.tgz" "http://$bar/api/apps/stage")
echo "stage: $staged"
key=$(printf '%s' "$staged" | python3 -c 'import json,sys; print(json.load(sys.stdin)["install_key"])')
echo "install: $(curl -sS -m 30 -X POST "http://$bar/api/apps/install?install_key=$key")"
curl -sS -m 10 "http://$bar/api/apps/list" | grep -q '"id":"app.local.agent_tallybar"' || { echo "app is not installed" >&2; exit 1; }
