import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer

import anims
import server

PERM = {"hook_event_name": "PermissionRequest", "session_id": "s", "key": "ls"}


class Clock:
    now = 100.0

    def __call__(self):
        return self.now


TWO = {"right": {"account": "work"}}


class BoardTest(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.board = server.Board(self.clock)

    def send(self, account, name, session="s"):
        self.board.event(account, {"hook_event_name": name, "session_id": session})

    def test_states(self):
        for name, want in (("SessionStart", "waiting"), ("UserPromptSubmit", "working"),
                           ("Notification", "waiting"), ("PostToolUse", "working"),
                           ("PermissionRequest", "asking"), ("PostToolUse", "working"),
                           ("Stop", "waiting"), ("SessionEnd", None)):
            self.send("home", name)
            self.assertEqual(self.board.state("home"), want, name)

    def test_waiting_session_outranks_working(self):
        self.send("work", "Stop", "one")
        self.send("work", "UserPromptSubmit", "two")
        self.assertEqual(self.board.state("work"), "waiting")

    def test_silent_session_is_forgotten(self):
        self.send("work", "Stop")
        self.clock.now += 8 * 3600 + 1
        self.assertIsNone(self.board.state("work"))

    def test_side_by_side(self):
        self.send("home", "UserPromptSubmit")
        self.send("work", "Stop")
        els = self.board.poll(TWO)["draw"]["elements"]
        paths = {e["id"]: e.get("path") for e in els if e["id"].startswith("bg")}
        self.assertEqual(paths, {"bg0": "working.anim", "bg1": "waiting.anim"})
        types = [e["type"] for e in els]
        self.board.event("home", {"hook_event_name": "SessionEnd", "session_id": "s"})
        self.assertEqual([e["type"] for e in self.board.poll(TWO)["draw"]["elements"]], types)
        self.assertEqual([e["text"] for e in els if e["type"] == "text"],
                         ["BUSY", "READY"])
        self.assertEqual(sum(e["id"].startswith("icon") for e in els), 2)

    def test_done_outranks_asking(self):
        self.send("work", "Stop", "one")
        self.board.event("work", PERM)
        self.assertEqual(self.board.state("work"), "waiting")

    def test_other_tool_finishing_keeps_prompt(self):
        self.board.event("home", PERM)
        self.board.event("home", dict(PERM, hook_event_name="PostToolUse", key="other"))
        self.assertEqual(self.board.state("home"), "asking")
        self.board.event("home", dict(PERM, hook_event_name="PostToolUse"))
        self.assertEqual(self.board.state("home"), "working")

    def test_notices(self):
        def notice(kind):
            self.board.event("home", {"hook_event_name": "Notification", "session_id": "s",
                                        "notification_type": kind})
            return self.board.state("home")

        self.assertEqual(notice("idle_prompt"), "waiting")
        self.assertEqual(notice("elicitation_dialog"), "asking")
        self.assertEqual(notice("idle_prompt"), "asking")   # the question is still open
        self.send("home", "PostToolUse")
        self.assertEqual(self.board.state("home"), "working")

    def test_asking_blinks_blue_once(self):
        self.send("home", "UserPromptSubmit")
        self.board.poll(TWO)
        self.board.event("home", PERM)
        draw = self.board.poll(TWO)["draw"]
        self.assertEqual(draw["elements"][0]["path"], "asking.anim")
        self.assertEqual(draw["led_notification_color"], server.BLUE)
        self.clock.now += server.FLASH_SECONDS
        self.assertNotIn("led_notification_color", self.board.poll(TWO)["draw"])


class DotsTest(unittest.TestCase):
    def test_dot_per_session_once_there_are_two(self):
        board = server.Board()

        def drawn():
            els = board.poll()["draw"]["elements"]
            return next(e for e in els if e["id"] == "dots0")["data"].split("\n")[7:-1]

        def send(session, name):
            board.event("home", {"hook_event_name": name, "session_id": session})

        send("one", "UserPromptSubmit")
        self.assertEqual(drawn(), ["."])
        send("two", "Stop")
        self.assertEqual(drawn(), [".kkkkkkk.", "kkbbkrrkk", "kkkkkkkkk"])
        send("one", "PermissionRequest")          # keeps its place
        self.assertEqual(drawn()[1], "kkiikrrkk")


class DeadSessionTest(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.board = server.Board(self.clock)

    def send(self, name, session, live=None, host="h"):
        event = {"hook_event_name": name, "session_id": session}
        if live is not None:
            event.update(live=live, host=host)
        self.board.event("home", event)

    def test_dead_session_is_dropped_at_the_next_event(self):
        self.send("Stop", "crashed", ["crashed"])
        self.send("UserPromptSubmit", "new", ["new"])
        self.assertEqual(self.board.session_states("home"), ["working"])

    def test_other_hosts_and_unlisted_events_are_left_alone(self):
        self.send("Stop", "elsewhere", ["elsewhere"], host="other")
        self.send("Stop", "no-list")
        self.send("UserPromptSubmit", "new", ["new"])
        self.assertEqual(len(self.board.session_states("home")), 3)

    def test_only_a_checkable_waiting_session_lasts_overnight(self):
        self.send("Stop", "checked", ["checked", "busy"])
        self.send("UserPromptSubmit", "busy", ["checked", "busy"])
        self.send("Stop", "unchecked")
        self.clock.now += 12 * 3600
        self.assertEqual(self.board.session_states("home"), ["waiting"])
        self.clock.now += 7 * 86400
        self.assertEqual(self.board.session_states("home"), [])

    def test_hook_lists_only_running_sessions(self):
        names = {}
        with open("hook.py") as f:
            exec(f.read().split("\ntry:\n")[0], names)
        with tempfile.TemporaryDirectory() as folder:
            for n, entry in enumerate([
                    {"pid": os.getpid(), "sessionId": "me"},
                    {"pid": os.getpid(), "sessionId": "reused", "procStart": "1"},
                    {"pid": 2 ** 22 + 1, "sessionId": "gone"}, {"nonsense": 1}]):
                with open("%s/%d.json" % (folder, n), "w") as f:
                    json.dump(entry, f)
            self.assertEqual(names["live_sessions"](folder), ["me"])
        self.assertIsNone(names["live_sessions"](folder))     # folder gone: don't know


class SettingsTest(unittest.TestCase):
    def test_one_account_is_centered(self):
        els = server.Board().poll({"right": {"account": ""}})["draw"]["elements"]
        self.assertEqual([e["x"] for e in els if e["type"] == "animation"], [0])
        self.assertEqual([e["path"] for e in els if e["type"] == "animation"], ["idle_wide.anim"])

    def test_one_block_shows_every_account(self):
        board = server.Board()
        for account in ("home", "anything"):
            board.event(account, {"hook_event_name": "UserPromptSubmit", "session_id": account})
        els = board.poll()["draw"]["elements"]
        self.assertIn("BUSY", [e.get("text") for e in els])
        notch = next(e for e in els if e["id"] == "dots0")
        self.assertIn("kkbbkbbkk", notch["data"])
        self.assertEqual(notch["x"], (72 - 9) // 2)       # centered on the full-width block
        board.event("anything", {"hook_event_name": "Stop", "session_id": "anything"})
        self.assertEqual(board.poll()["draw"]["elements"][0]["path"], "flash1_wide.anim")

    def test_bad_values_fall_back(self):
        view = server.view_settings({"left": {"icon": "custom", "art": "##/#"}, "words": "x",
                                     "alerts": {"input_light": "red"}, "stale_hours": "1"})
        self.assertEqual(view["accounts"][0][1], server.ICONS["house"])
        self.assertEqual(view["words"]["asking"], "INPUT")
        self.assertEqual(view["lights"]["asking"], server.BLUE)
        self.assertEqual(view["stale"], 8 * 3600)

    def test_settings_shape_the_screen(self):
        board = server.Board()
        board.event("me", {"hook_event_name": "UserPromptSubmit", "session_id": "s"})
        board.poll()
        values = {"left": {"account": "me", "icon": "custom", "art": "/".join(["#"] * 8)},
                  "words": {"busy": "WORK"}, "alerts": {"blink": False, "burst": False}}
        draw = board.poll(values)["draw"]
        self.assertIn("WORK", [e.get("text") for e in draw["elements"]])
        board.event("me", {"hook_event_name": "Stop", "session_id": "s"})
        draw = board.poll(values)["draw"]
        self.assertEqual(draw["elements"][0]["path"], "waiting_wide.anim")
        self.assertNotIn("led_notification_color", draw)

    def test_schema_defaults_match(self):
        def defaults(fields):
            return {k: defaults(f["fields"]) if f["type"] == "group" else f["default"]
                    for k, f in fields.items()}

        with open("app/appmeta/settings.json") as f:
            values = defaults(json.load(f)["fields"])
        self.assertEqual(server.view_settings(values), server.view_settings({}))
        with open("hooks.example.json") as f:
            self.assertIn("PermissionRequest", json.load(f)["hooks"])


class FlashTest(unittest.TestCase):
    def test_burst_only_when_work_finishes(self):
        clock = Clock()
        board = server.Board(clock)

        def section(name):
            board.event("home", {"hook_event_name": name, "session_id": "s"})
            return board.poll(TWO)["draw"]["elements"][0]["path"]

        self.assertEqual(section("SessionStart"), "waiting.anim")   # was not working before
        section("UserPromptSubmit")
        self.assertEqual(section("Stop"), "flash1.anim")
        clock.now += server.FLASH_SECONDS
        self.assertEqual(board.poll(TWO)["draw"]["elements"][0]["path"], "waiting.anim")

    def test_each_finish_replays_the_burst(self):
        board = server.Board(Clock())
        paths = []
        for session in ("one", "two"):
            for name in ("UserPromptSubmit", "Stop"):
                board.event("home", {"hook_event_name": name, "session_id": session})
            paths.append(board.poll()["draw"]["elements"][0]["path"])
        self.assertEqual(paths, ["flash1_wide.anim", "flash0_wide.anim"])

    def test_led_blinks_only_for_news(self):
        clock = Clock()
        board = server.Board(clock)

        def led(account, name):
            board.event(account, {"hook_event_name": name, "session_id": "s"})
            return board.poll(TWO)["draw"].get("led_notification_color")

        led("work", "UserPromptSubmit")
        self.assertEqual(led("work", "Stop"), server.GREEN)
        clock.now += server.FLASH_SECONDS
        self.assertIsNone(board.poll(TWO)["draw"].get("led_notification_color"))
        self.assertIsNone(led("home", "UserPromptSubmit"))   # work is still green


class AnimTest(unittest.TestCase):
    def test_file_layout(self):
        import struct
        for name, make in anims.FILES.items():
            data = make()
            head = struct.unpack_from(anims.HEADER, data)
            width = 72 if name.endswith("_wide.anim") else 35
            self.assertEqual(head[:4], (b"bicycle1", 0, width, 16))
            table, frames, count, total = head[-4:]
            self.assertEqual(len(data), struct.calcsize(anims.HEADER) + table + frames)
            self.assertEqual(frames, total * (5 + width * 16 * 3))


class HookTest(unittest.TestCase):
    def test_hook_withholds_content(self):
        code = open("hook.py").read().split("\ntry:\n")[0]
        names = {}
        exec(code, names)
        sent = names["slim"]({"hook_event_name": "PostToolUse", "session_id": "s", "cwd": "/w",
                              "tool_name": "Bash", "tool_input": {"command": "secret"},
                              "tool_response": "secret", "prompt": "secret"})
        self.assertEqual(sorted(sent), ["hook_event_name", "key", "session_id"])
        asked = {"tool_name": "AskUserQuestion", "tool_input": {"questions": 1}}
        answered = {"tool_name": "AskUserQuestion", "tool_input": {"answers": 2}}
        self.assertEqual(names["slim"](asked)["key"], names["slim"](answered)["key"])

    def test_hook_end_to_end(self):
        board = server.Board()
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(board, "t"))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.shutdown)
        with tempfile.TemporaryDirectory() as home:
            os.makedirs(home + "/.config/agent-tallybar")
            with open(home + "/.config/agent-tallybar/config.json", "w") as f:
                json.dump({"url": "http://127.0.0.1:%d" % httpd.server_port, "token": "t"}, f)
            out = subprocess.run([sys.executable, "hook.py", "home"], text=True,
                                 input=json.dumps(dict(PERM, tool_name="Bash")),
                                 capture_output=True, env=dict(os.environ, HOME=home),
                                 timeout=20).stdout
        self.assertEqual(out, "")          # never answers the prompt
        self.assertEqual(board.state("home"), "asking")

    def test_bad_token(self):
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(server.Board(), "t"))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.shutdown)
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen("http://127.0.0.1:%d/app/state" % httpd.server_port, data=b"{}")
        self.assertEqual(caught.exception.code, 403)


if __name__ == "__main__":
    unittest.main()
