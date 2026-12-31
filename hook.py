#!/usr/bin/env python3
"""Claude Code hook: forward the event to the agent-tallybar service.

Usage: hook.py [ACCOUNT]. ACCOUNT only matters when the display shows two accounts;
it defaults to "account" in the config, or "home". Never fails: if anything goes wrong it prints nothing,
so Claude Code carries on as usual.
"""
import hashlib
import json
import os
import socket
import sys
import urllib.request

# ADAPTING THIS TO ANOTHER AGENT OR HARNESS
#
# The service wants a few facts per event, as JSON posted to /hook with the
# token in X-Token:
#
#   {"account": "home",
#    "event": {"hook_event_name": "...",   required, see below
#              "session_id": "...",        required, stable for one conversation
#              "notification_type": "...", for Notification
#              "key": "...",               identifies a tool call
#              "host": "...",              identifies where "live" was gathered
#              "live": ["...", ...]}}      every session still running there
#
# EVENT NAMES are Claude Code's; Board.event in server.py turns them into states.
# Map your harness's events onto these:
#
#   SessionStart              a session opened                        ready
#   UserPromptSubmit          the person sent a message               busy
#   PermissionRequest         a prompt is open                        input
#   PreToolUse                only for tools that ask the person      input
#   Notification              see notification_type                   input or ready
#   PostToolUse(Failure)      a tool finished, so work goes on        busy
#   Stop                      the turn ended                          ready
#   SessionEnd                closed cleanly                          forgotten
#
# CASES TO CONSIDER
#
# 1. Answering a prompt usually sends no event of its own. The next tool result
#    ends the input state, so "key" must match between the request and that
#    result (see QUESTIONS below for tools whose input changes when answered).
# 2. Tools run in parallel. One finishing must not hide another's prompt, which
#    is the other reason for "key".
# 3. A session can die without saying so: a killed terminal, a crash, a reboot.
#    Its last state would linger, and because ready outranks everything it would
#    hide the sessions still working. So each event carries "live", and the
#    service drops this host's sessions that are not in it. See live_sessions().
# 4. "live" must be complete or absent. A partial list removes real sessions, so
#    send nothing when unsure. The service then just expires sessions by age, and
#    sooner than it would a session it can check.
# 5. A dead session is only noticed at the next event from the same host. If the
#    machine is switched off, its sessions wait out their expiry.
# 6. Several machines may share one account, so "host" keeps one machine's list
#    from removing another's sessions.
# 7. A session's ID can change while its process lives on (Claude Code's /clear).
#    Listing by session ID, not process ID, retires the old one.
# 8. Subagents report under their parent's session ID, so they are not sessions.
# 9. A hook must never break the agent: no output, a short timeout, and every
#    failure swallowed.

# Answering changes these tools' input, so they are matched by name alone.
QUESTIONS = ("AskUserQuestion", "ExitPlanMode")


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def process_start(pid):
    """When the process started, as Linux counts it; None where that is unknown."""
    try:
        with open("/proc/%d/stat" % pid) as f:
            return f.read().rsplit(")", 1)[1].split()[19]
    except (OSError, IndexError):
        return None


def running(entry):
    """Whether the process described by a session file is still that process."""
    pid = entry["pid"]
    try:
        os.kill(pid, 0)           # signal 0 only asks whether the process exists
    except PermissionError:
        pass                      # it exists and belongs to someone else
    except OSError:
        return False
    # Process IDs get reused, above all after a reboot.
    began, now = entry.get("procStart"), process_start(pid)
    return began is None or now is None or str(began) == now


def live_sessions(folder):
    """IDs of the Claude Code sessions running on this machine, or None.

    Claude Code keeps <config>/sessions/<pid>.json for each process. The folder is
    internal and undocumented, so anything unexpected means "don't know".
    Another harness needs its own answer here: a registry like this one, a list
    command, or one that the hooks keep themselves (session ID and the agent's
    process ID, written at SessionStart).
    """
    if os.name != "posix":
        return None               # on Windows, os.kill(pid, 0) is not harmless
    try:
        names = [n for n in os.listdir(folder) if n.endswith(".json")]
    except OSError:
        return None
    live = []
    for name in names:
        try:
            with open(os.path.join(folder, name)) as f:
                entry = json.load(f)
            if running(entry):
                live.append(entry["sessionId"])
        except (OSError, ValueError, KeyError, TypeError):
            continue              # half written, or not what we expect
    return live


def slim(event):
    """Send only what the service needs. Prompts, commands and output stay here."""
    keys = ("hook_event_name", "session_id", "notification_type")
    keep = {k: event[k] for k in keys if k in event}
    tool = event.get("tool_name")
    if tool:
        data = None if tool in QUESTIONS else event.get("tool_input")
        keep["key"] = digest(json.dumps([tool, data], sort_keys=True))
    config = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    live = live_sessions(os.path.join(config, "sessions"))
    # Trust the list only if it includes the session that is speaking (case 4).
    if live is not None and event.get("session_id") in live:
        keep["host"] = digest(socket.gethostname() + "\n" + config)[:16]
        keep["live"] = live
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
