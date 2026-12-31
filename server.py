"""Claude Code hooks in, a screen description for the BUSY Bar app out.

The service never calls the Bar. The app on the Bar polls /app/state, sending
its settings, which decide what is drawn.
"""
import json
import os
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

APP_ID = "app.local.agent_tallybar"
GREEN, ORANGE, BLUE, BLACK = "#00FF00FF", "#FF7A1AFF", "#30B0FFFF", "#000000FF"
# Each block top to bottom: a pale sheen fading into the body, then a shaded lip.
SHADES = {
    "waiting": ("#C8FFC8", "#98FF98", "#6CFF6C", "#44FF44", "#22FF22") + (GREEN[:7],) * 10
               + ("#00B400",),
    "working": ("#FFD8B0", "#FFC088", "#FFAA64", "#FF9844", "#FF882C") + (ORANGE[:7],) * 10
               + ("#C05000",),
    "asking": ("#D8F0FF", "#B0E0FF", "#88D0FF", "#68C4FF", "#4CBAFF") + (BLUE[:7],) * 10
              + ("#0070B8",),
    None: ("#404040", "#343434", "#2A2A2A", "#222222", "#1C1C1C") + ("#181818",) * 10
          + ("#101010",),
}
BLOCK_WIDTH = 35
SCREEN_WIDTH = 72
MAX_DOTS = (BLOCK_WIDTH - 3) // 3    # each dash and its gap take three pixels
FLASH_SECONDS = 3.2    # how long news lasts: the finished burst and the LED blink
# Notification types that mean a question is open.
ASKING_NOTICES = {"permission_prompt", "elicitation_dialog", "elicitation_url_dialog",
                  "agent_needs_input"}

def label(eid, value, x, y, color):
    return {"id": eid, "type": "text", "text": value, "x": x, "y": y, "font": "small",
            "color": color, "display": "front", "align": "center", "z_index": 1}


# Built-in icons: 8 rows, 9 wide so that a roof or a handle sits dead center.
ICONS = {
    "house": ("....#....",
              "...###...",
              "..#####..",
              ".#######.",
              "#########",
              ".#######.",
              ".###.###.",
              ".###.###."),
    "briefcase": ("...###...",
                  "...#.#...",
                  "#########",
                  "#########",
                  "####.####",
                  "#########",
                  "#########",
                  "#########"),
}
# Words that look centered one pixel to the left next to a built-in icon.
NUDGE = {"house": {"working"}}
WORDS = {"asking": ("input", "INPUT"), "working": ("busy", "BUSY"),
         "waiting": ("ready", "READY"), None: ("idle", "IDLE")}
LIGHTS = {"asking": ("input_light", BLUE), "waiting": ("ready_light", GREEN)}
SIDES = (("left", "home", "house"), ("right", "", "briefcase"))


def group(values, name):
    found = values.get(name) if isinstance(values, dict) else None
    return found if isinstance(found, dict) else {}


def art(side, fallback):
    """The icon rows for a side, and the states whose word it nudges."""
    name = side.get("icon", fallback)
    if name == "custom":
        rows = tuple(str(side.get("art", "")).split("/"))
        if (len(rows) == 8 and len({len(r) for r in rows}) == 1
                and 1 <= len(rows[0]) <= 9 and not set("".join(rows)) - set(".#")):
            return rows, set()
        name = fallback   # a half-typed icon must not break the screen
    if name not in ICONS:
        name = fallback
    return ICONS[name], NUDGE.get(name, set())


def color(value, fallback):
    """#RRGGBB or #RRGGBBAA to the latter."""
    if not (isinstance(value, str) and re.fullmatch("#[0-9A-Fa-f]{6}([0-9A-Fa-f]{2})?", value)):
        return fallback
    return value if len(value) == 9 else value + "FF"


def view_settings(values):
    """The app's settings, with anything missing or wrong replaced by its default."""
    accounts = []
    for key, default_name, default_icon in SIDES:
        side = group(values, key)
        name = str(side.get("account", default_name)).strip()
        if name:
            accounts.append((name,) + art(side, default_icon))
    words, alerts = group(values, "words"), group(values, "alerts")
    def seconds(key, default):
        hours = values.get(key) if isinstance(values, dict) else None
        return (hours if isinstance(hours, int) and hours > 0 else default) * 3600

    if not str(group(values, "right").get("account", "")).strip():
        # One block: show every session, whatever account its hook names.
        accounts = [(None,) + art(group(values, "left"), "house")]
    return {
        "accounts": accounts,
        "words": {state: ascii_only(str(words.get(key, default)))[:5] or " "
                  for state, (key, default) in WORDS.items()},
        "lights": {state: color(alerts.get(key), default)
                   for state, (key, default) in LIGHTS.items()},
        "blink": alerts.get("blink", True) is not False,
        "burst": alerts.get("burst", True) is not False,
        "stale": seconds("stale_hours", 8),
        "waiting": seconds("waiting_hours", 168),
    }


def ascii_only(text):
    return "".join(c if " " <= c <= "~" else "?" for c in text)


def icon(eid, rows, x, y, color):
    """A one-color bitmap, transparent where the rows have dots."""
    data = ["! XPM2", "%d %d 2 1" % (len(rows[0]), len(rows)), ". c none",
            "# c " + color[:7]] + list(rows)
    return {"id": eid, "type": "xpmbitmap", "data": "\n".join(data) + "\n", "x": x, "y": y,
            "display": "front", "align": "mid_left", "z_index": 1}


def dots(eid, left, width, states):
    """A notch cut into the bottom of a block, with a dash for each session.

    Always present, and blank below two sessions: the app redraws from scratch
    when elements come or go.
    """
    states = states[:MAX_DOTS] if len(states) > 1 else []
    codes = {"asking": "i", "waiting": "r", "working": "b"}
    if states:
        middle = "kk" + "k".join(codes[s] * 2 for s in states) + "kk"
        rows = ["." + "k" * (len(middle) - 2) + ".", middle, "k" * len(middle)]   # square at the bottom
    else:
        rows = ["."]
    data = ["! XPM2", "%d %d 5 1" % (len(rows[0]), len(rows)), ". c none", "k c #000000",
            "i c " + BLUE[:7], "r c " + GREEN[:7], "b c " + ORANGE[:7]] + rows
    return {"id": eid, "type": "xpmbitmap", "data": "\n".join(data) + "\n",
            "x": left + (width - len(rows[0])) // 2, "y": 16 - len(rows),
            "display": "front", "align": "top_left", "z_index": 1}


def animation(eid, x, path, loop):
    # One sequence per file: the Bar switches when the path changes, but stayed on
    # the last frame when asked to move to another section of the same file.
    return {"id": eid, "type": "animation", "path": path, "loop": loop, "x": x, "y": 0,
            "display": "front", "align": "top_left", "z_index": 0}


def payload(elements, led):
    body = {"application_name": APP_ID, "elements": elements}
    if led:
        body["led_notification_color"] = led
    return body


class Board:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.Lock()
        self.sessions = {}     # (account, session) -> (state, time)
        self.asks = {}         # (account, session) -> keys of the tool calls awaiting you
        self.hosts = {}        # (account, session) -> where its hook can tell it is alive
        self.finished = {}     # account -> (when a session last finished, how many have)
        self.asked = {}        # account -> when a session last started asking
        # Start from the clock: after a restart the app must not take a new screen
        # for the one it already drew.
        self.rev, self.view = int(time.time()), None

    def forget(self, who):
        for table in (self.sessions, self.asks, self.hosts):
            table.pop(who, None)

    def prune(self, account, host, live):
        """Drop this host's sessions that are no longer running."""
        for who in [w for w, h in self.hosts.items()
                    if w[0] == account and h == host and w[1] not in live]:
            self.forget(who)

    def session_states(self, account, stale=8 * 3600, waiting=7 * 86400):
        """The state of each live session, in the order they first appeared.

        An account of None means every session.
        """
        now = self.clock()
        # A ready or asking session may sit overnight. Only one that its host can
        # vouch for gets that long; otherwise a dead one would linger for days.
        return [state for key, (state, at) in self.sessions.items()
                if account in (None, key[0])
                and now - at < (waiting if state != "working" and key in self.hosts else stale)]

    def state(self, account, stale=8 * 3600, waiting=7 * 86400):
        """A finished session outranks one asking for you, then ones still working."""
        states = self.session_states(account, stale, waiting)
        return next((s for s in ("waiting", "asking", "working") if s in states), None)

    def event(self, account, event):
        """Handle one hook event."""
        name = event.get("hook_event_name")
        who = (account, event.get("session_id", ""))
        key = event.get("key")   # hash of the tool call, made by hook.py
        with self.lock:
            before = self.sessions.get(who, (None,))[0]
            asking = before == "asking"
            live, host = event.get("live"), event.get("host")
            if isinstance(live, list) and isinstance(host, str):
                self.prune(account, host, set(live) | {who[1]})
                self.hosts[who] = host
            if name == "SessionEnd":
                self.forget(who)
                return
            if name in ("SessionStart", "Stop"):
                state = "waiting"
            elif name == "UserPromptSubmit":
                state = "working"
            elif name in ("PermissionRequest", "PreToolUse"):
                state = "asking"
                self.asks.setdefault(who, set()).add(key)
            elif name == "Notification":
                if event.get("notification_type") in ASKING_NOTICES:
                    state = "asking"
                else:   # "you have been idle" must not hide an open question
                    state = "asking" if asking else "waiting"
            elif name in ("PostToolUse", "PostToolUseFailure"):
                keys = self.asks.get(who, set())
                keys.discard(key)
                # A parallel tool finishing must not hide another tool's prompt.
                state = "asking" if keys else "working"
            else:
                return
            if state != "asking" or name in ("SessionStart", "Stop", "UserPromptSubmit"):
                self.asks.pop(who, None)
            self.sessions[who] = (state, self.clock())
            # News is per session, so it shows even if the block already says the same.
            if state == "waiting" and before in ("working", "asking"):
                self.finished[account] = (self.clock(), self.finished.get(account, (0, 0))[1] + 1)
            elif state == "asking" and before != "asking":
                self.asked[account] = self.clock()

    def screen(self, view):
        """One solid block per account, side by side; a single one fills the screen."""
        els, news = [], set()
        accounts = view["accounts"]
        for n, (account, rows, nudged) in enumerate(accounts):
            state = self.state(account, view["stale"], view["waiting"])
            word, ink = view["words"][state], BLACK if state else "#808080FF"
            # A single block fills the screen, its icon and word staying in the middle.
            single = len(accounts) == 1
            left = 18 if single else 37 * n
            back, width = (0, SCREEN_WIDTH) if single else (left, BLOCK_WIDTH)
            recent = lambda at: self.clock() - at < FLASH_SECONDS
            mine = [v for who, v in self.finished.items() if account in (None, who)]
            done, count = any(recent(at) for at, _ in mine), sum(n for _, n in mine)
            asked = any(recent(at) for who, at in self.asked.items() if account in (None, who))
            # Blink only for news: a redraw caused by the other account stays dark.
            news |= ({"waiting"} if done else set()) | ({"asking"} if asked else set())
            # Always an animation: the Bar rejects a redraw that changes an element's type.
            burst = done and state == "waiting" and view["burst"]
            path = (state or "idle") + ".anim"
            if burst:
                # The Bar restarts an animation only when the path changes, so take turns.
                path = "flash%d.anim" % (count % 2)
            if single:
                path = path.replace(".anim", "_wide.anim")
            els.append(animation("bg%d" % n, back, path, loop=not burst))
            els.append(icon("icon%d" % n, rows, left + 1, 8, ink))
            nudge = 1 if state == "asking" or state in nudged else 0   # looks centered
            els.append(label("word%d" % n, word, left + 23 - nudge, 8, ink))
            els.append(dots("dots%d" % n, back, width, self.session_states(account, view["stale"], view["waiting"])))
        led = None
        if view["blink"] and news:
            led = view["lights"]["asking" if "asking" in news else "waiting"]
        return payload(els, led)

    def poll(self, values=None):
        view = view_settings(values or {})
        with self.lock:
            draw = self.screen(view)
            if draw != self.view:
                self.rev, self.view = self.rev + 1, draw
            return {"rev": self.rev, "draw": self.view}


def make_handler(board, token):
    class Handler(BaseHTTPRequestHandler):
        timeout = 15

        def reply(self, code, body=None):
            data = b"" if body is None else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def authorized(self):
            if self.headers.get("X-Token") == token:
                return True
            self.reply(403)
            return False

        def do_POST(self):
            if not self.authorized():
                return
            try:
                length = int(self.headers.get("Content-Length", 0))
                data = json.loads(self.rfile.read(min(length, 1 << 20)))
                if self.path == "/hook":
                    board.event(data["account"], data["event"])
                    self.reply(200)
                elif self.path == "/app/state":
                    self.reply(200, board.poll(data.get("settings")))
                else:
                    self.reply(404)
            except (ValueError, KeyError, TypeError, AttributeError):
                self.reply(400)

        def log_message(self, *args):
            pass

    return Handler


if __name__ == "__main__":
    token = os.environ.get("TOKEN")
    if not token:
        raise SystemExit("set TOKEN to a long random string")
    board = Board()
    server = ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("LISTEN_PORT", 8100))),
                                 make_handler(board, token))
    server.serve_forever()
