#!/usr/bin/env python3
"""Claude Code hook: forward the event to the agent-tallybar service.

Usage: hook.py [ACCOUNT]. ACCOUNT only matters when the display shows two accounts;
it defaults to "account" in the config, or "home". Never fails: if anything goes wrong it prints nothing,
so Claude Code carries on as usual.
"""
import hashlib
import json
import os
import sys
import urllib.request

# Answering changes these tools' input, so they are matched by name alone.
QUESTIONS = ("AskUserQuestion", "ExitPlanMode")


def slim(event):
    """Send only what the service needs. Prompts, commands and output stay here."""
    keys = ("hook_event_name", "session_id", "notification_type")
    keep = {k: event[k] for k in keys if k in event}
    tool = event.get("tool_name")
    if tool:
        data = None if tool in QUESTIONS else event.get("tool_input")
        raw = json.dumps([tool, data], sort_keys=True)
        keep["key"] = hashlib.sha256(raw.encode()).hexdigest()
    return keep


try:
    with open(os.path.expanduser("~/.config/agent-tallybar/config.json")) as f:
        config = json.load(f)
    event = json.load(sys.stdin)
    request = urllib.request.Request(
        config["url"] + "/hook",
        data=json.dumps({"account": sys.argv[1] if len(sys.argv) > 1 else config.get("account", "home"), "event": slim(event)}).encode(),
        headers={"X-Token": config["token"]})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    # Nothing is written to stdout, so no hook can ever answer for you.
    opener.open(request, timeout=2).close()
except Exception:
    pass
