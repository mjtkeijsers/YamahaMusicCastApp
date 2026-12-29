"""HTTP demo isolation; test only fake Yamaha transports and localhost."""

import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from home_audio.demo_session import DemoSessions
from home_audio.types import Error, JsonObject
from server import Controller, make_handler
from test_business import RecordedTransport


class DemoSessionTests(unittest.TestCase):
    def test_isolated_review_sessions_use_separate_fake_players_and_expire(
        self,
    ) -> None:
        sessions = DemoSessions()
        a, b = sessions.create("en"), sessions.create("fr")
        first, second = sessions.get(a), sessions.get(b)
        assert first is not None and second is not None
        self.assertNotEqual(first.token, second.token)
        self.assertTrue(first.controller.demo)
        self.assertEqual(len(first.controller.cfg["devices"]), 3)
        self.assertEqual(len(first.controller.cfg.get("presets", [])), 2)
        self.assertEqual(
            first.controller.cfg["devices"]["192.168.99.1"]["name"], "Living room"
        )
        self.assertEqual(
            second.controller.cfg["devices"]["192.168.99.1"]["name"], "Salon"
        )
        first.touched -= 7201
        self.assertIsNone(sessions.get(a))
        self.assertIsNotNone(sessions.get(b))
        sessions.close(b)
        self.assertIsNone(sessions.get(b))

    def test_demo_count_is_bounded(self) -> None:
        sessions = DemoSessions()
        for _ in range(16):
            sessions.create("nl")
        with self.assertRaisesRegex(Error, "Demomodus niet beschikbaar"):
            sessions.create("nl")

    def test_demo_http_never_reads_or_mutates_live_controller_after_entry(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            live = Controller(True)
            live.demo = False
            fake = RecordedTransport()
            live.api = fake
            live.config = Path(temp) / "config.json"
            live.state()
            original = live.config.read_bytes()
            server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(live))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{server.server_port}"

            def get(path: str) -> JsonObject:
                with urlopen(base + path) as r:
                    return json.load(r)

            def post(path: str, token: str, body: JsonObject) -> JsonObject:
                with urlopen(
                    Request(
                        base + path,
                        data=json.dumps(body).encode(),
                        headers={
                            "Content-Type": "application/json",
                            "X-Home-Token": token,
                            "X-Home-Language": "en",
                        },
                    )
                ) as r:
                    return json.load(r)

            try:
                token = get("/api/state")["token"]
                fake.calls.clear()
                one = post("/api/demo/start", token, {})["path"].rstrip("/")
                two = post("/api/demo/start", token, {})["path"].rstrip("/")
                self.assertNotEqual(one, two)
                a, b = get(one + "/api/state"), get(two + "/api/state")
                self.assertTrue(a["demo"])
                self.assertEqual(len(a["devices"]), 3)
                self.assertEqual(len(a["presets"]), 2)
                self.assertNotEqual(a["token"], token)
                self.assertNotEqual(a["token"], b["token"])
                with urlopen(base + one + "/") as r:
                    page = r.read()
                    self.assertIn(b'id="exitDemo" type="button"', page)
                    self.assertIn(b'id="liveTest" class="live-test" hidden', page)
                    self.assertIn(b'id="startDemo" hidden', page)
                    self.assertIn(
                        b'rel="apple-touch-icon" href="/concento-blue.png?v=1"', page
                    )
                    self.assertIn(
                        b'rel="icon" type="image/x-icon" href="/concento-blue-tab.ico?v=1"',
                        page,
                    )
                    for size in (16, 32):
                        self.assertIn(
                            f'sizes="{size}x{size}" href="/concento-blue-tab-{size}.png?v=1"'.encode(),
                            page,
                        )
                    self.assertNotIn(b"/concento.png?v=1", page)
                    self.assertNotIn(b"/concento-tab", page)
                # Embedded demo has blue assets even when opened from production.
                with urlopen(base + "/favicon.ico") as r:
                    gold_icon = r.read()
                with urlopen(base + one + "/favicon.ico") as r:
                    blue_icon = r.read()
                with urlopen(base + "/concento-blue-tab.ico?v=1") as r:
                    self.assertEqual(blue_icon, r.read())
                self.assertNotEqual(gold_icon, blue_icon)

                with patch("home_audio.player_power.time.sleep", return_value=None):
                    post(
                        one + "/api/action",
                        a["token"],
                        {"action": "activate_preset", "id": "preset_2"},
                    )
                state = get(one + "/api/state")
                self.assertEqual(state["devices"][1]["status"]["input"], "spotify")
                other = get(two + "/api/state")
                self.assertEqual(other["devices"][1]["status"]["power"], "standby")
                with self.assertRaises(HTTPError) as err:
                    post(
                        two + "/api/action",
                        a["token"],
                        {"action": "forget", "ip": "192.168.99.1"},
                    )
                self.assertEqual(err.exception.code, 403)
                with self.assertRaises(HTTPError) as err:
                    post(
                        "/api/action",
                        a["token"],
                        {"action": "forget", "ip": "192.168.99.1"},
                    )
                self.assertEqual(err.exception.code, 403)
                with self.assertRaises(HTTPError):
                    post(
                        one + "/api/action",
                        a["token"],
                        {"action": "add", "ip": "192.168.1.1"},
                    )
                with self.assertRaises(HTTPError):
                    get(one + "/api/radio-artwork?url=https://static.airable.io/a.png")
                post(one + "/api/demo/exit", a["token"], {})
                with self.assertRaises(HTTPError) as err:
                    get(one + "/api/state")
                self.assertEqual(err.exception.code, 404)
                self.assertEqual(len(get(two + "/api/state")["devices"]), 3)
                self.assertEqual(fake.calls, [])
                self.assertEqual(live.config.read_bytes(), original)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=3)
