import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import cast

from home_audio.demo import Demo
from home_audio.types import ROOT, JsonObject
from server import ZERO, Controller, Error, local_ip, make_handler


class Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.c = Controller(True)
        self.demo = cast(Demo, self.c.api)
        self.a, self.b, self.r, self.y, self.z = list(self.demo.devices)
        self.c.state()

    def test_features(self) -> None:
        st = self.c.state()
        self.assertEqual(len(st["devices"]), 5)
        self.assertIn("phono", st["devices"][0]["inputs"])
        self.assertNotIn("phono", st["devices"][2]["inputs"])
        self.assertIn("stereo", st["devices"][3]["modes"])

    def test_volume_and_mode(self) -> None:
        self.c.setting(self.y, "volume", 1000)
        self.assertEqual(self.c.ready(self.y)["status"]["volume"], 50)
        self.c.setting(self.y, "mode", "movie")
        self.assertEqual(self.c.ready(self.y)["status"]["sound_program"], "movie")
        with self.assertRaises(Error):
            self.c.setting(self.r, "source", "phono")

    def test_group_then_vinyl(self) -> None:
        self.c.group(self.a, [self.b, self.r, self.y, self.z])
        self.assertEqual(self.c.ready(self.a)["dist"]["role"], "server")
        self.assertEqual(self.c.ready(self.z)["dist"]["role"], "client")
        self.c.vinyl()
        for d in self.c.state()["devices"]:
            self.assertEqual(d["dist"]["role"], "none")
        self.assertEqual(self.c.ready(self.a)["status"]["input"], "phono")
        self.assertEqual(self.c.ready(self.b)["status"]["input"], "cd")

    def test_vinyl_recovery_dissolves_known_server_without_contacting_unknown_member(
        self,
    ) -> None:
        self.demo.devices[self.a]["dist"].update(
            role="server",
            group_id="A" * 32,
            client_list=[{"ip_address": "192.168.99.97"}],
        )
        contacted = []
        original = self.c.api

        def track(
            ip: str,
            path: str,
            params: JsonObject | None = None,
            body: JsonObject | None = None,
        ) -> JsonObject:
            contacted.append(ip)
            return original(ip, path, params, body)

        self.c.api = track
        self.c.vinyl()
        self.assertNotIn("192.168.99.97", contacted)
        self.assertEqual(self.c.ready(self.a)["dist"]["role"], "none")
        self.assertEqual(self.c.ready(self.a)["status"]["input"], "phono")

    def test_invalid_group(self) -> None:
        with self.assertRaises(Error):
            self.c.group(self.a, [self.a])

    def test_local_ip(self) -> None:
        for addr in (
            "8.8.8.8",
            "127.0.0.1",
            "169.254.169.254",
            "192.168.1.1:80",
            "example.com",
        ):
            with self.assertRaises(Error):
                local_ip(addr)

    def test_rollback(self) -> None:
        orig = self.c.api

        def fail(
            ip: str,
            path: str,
            params: JsonObject | None = None,
            body: JsonObject | None = None,
        ) -> JsonObject:
            if path == "dist/startDistribution":
                raise Error("test failure")
            return orig(ip, path, params, body)

        self.c.api = fail
        with self.assertRaises(Error):
            self.c.group(self.a, [self.b])
        self.assertEqual(self.c.ready(self.a)["dist"]["group_id"], ZERO)
        self.assertEqual(self.c.ready(self.b)["dist"]["group_id"], ZERO)

    def test_home_screen_and_browser_icon_match_server_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for demo, live_test, icon, version in (
                (False, False, "classic-linux.png", 1),
                (True, False, "classic-blue.png", 1),
                (False, True, "classic-blue.png", 1),
            ):
                with self.subTest(demo=demo, live_test=live_test):
                    controller = Controller(demo, Path(tmp) / "config.json")
                    srv = ThreadingHTTPServer(
                        ("127.0.0.1", 0), make_handler(controller, live_test=live_test)
                    )
                    thread = threading.Thread(target=srv.serve_forever, daemon=True)
                    thread.start()
                    base = f"http://127.0.0.1:{srv.server_port}"
                    try:
                        with urllib.request.urlopen(base) as response:
                            page = response.read().decode()
                        url = f"/{icon}?v={version}"
                        self.assertIn(f'rel="apple-touch-icon" href="{url}"', page)
                        self.assertIn(f'rel="icon" type="image/png" href="{url}"', page)
                        self.assertNotIn(
                            "classic-linux.png"
                            if demo or live_test
                            else "classic-blue.png",
                            page,
                        )
                        self.assertEqual(
                            'id="liveTest" class="live-test" hidden' in page,
                            not live_test,
                        )
                        self.assertEqual(controller.demo, demo)
                        with urllib.request.urlopen(base + url) as response:
                            self.assertEqual(
                                response.headers["Content-Type"], "image/png"
                            )
                            self.assertEqual(
                                response.read(), (ROOT / "static" / icon).read_bytes()
                            )
                    finally:
                        srv.shutdown()
                        srv.server_close()
                        thread.join()

    def test_http(self) -> None:
        srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.c))
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        base = f"http://127.0.0.1:{srv.server_port}"
        try:
            page = urllib.request.urlopen(base).read()
            self.assertIn(b"Home Audio", page)
            self.assertIn(b'src="/room-order.js"', page)
            with urllib.request.urlopen(base + "/room-order.js") as asset:
                self.assertIn(b"function orderRoomCards", asset.read())
            for ip in (self.b, self.r, self.y, self.z):
                self.c.setting(ip, "power", "standby")
            state = json.load(urllib.request.urlopen(base + "/api/state"))
            data = json.dumps(
                {
                    "action": "device",
                    "ip": self.a,
                    "kind": "source",
                    "value": "cd",
                    "power_context": state["power_context"],
                }
            ).encode()
            req = urllib.request.Request(
                base + "/api/action",
                data=data,
                headers={
                    "Content-Type": "application/json",
                    "X-Home-Token": state["token"],
                },
            )
            self.assertIn("message", json.load(urllib.request.urlopen(req)))
            self.assertEqual(self.c.ready(self.a)["status"]["input"], "cd")
            with self.assertRaises(urllib.error.HTTPError) as err:
                urllib.request.urlopen(
                    urllib.request.Request(base + "/api/action", data=data)
                )
            self.assertEqual(err.exception.code, 403)
        finally:
            srv.shutdown()
            srv.server_close()
            t.join()


if __name__ == "__main__":
    unittest.main()
