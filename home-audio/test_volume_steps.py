"""Volume slider safety on a recorded Yamaha transport; no real players."""

import json
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from home_audio.types import Error, JsonObject
from home_audio.volume_steps import step_volumes
from server import Controller, make_handler
from test_business import RecordedTransport


class VolumeStepsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.c = Controller(True)
        self.fake = RecordedTransport()
        self.c.api = self.fake
        self.a, self.b, self.r, self.y, self.z = self.fake.demo.devices
        self.c.state()
        self.clock = 10.0
        clock = patch(
            "home_audio.volume_steps.time.monotonic", side_effect=lambda: self.clock
        )
        clock.start()
        self.addCleanup(clock.stop)
        self.fake.calls.clear()

    def status(self, ip: str) -> JsonObject:
        return self.fake.demo.devices[ip]["status"]

    def room(self, ip: str, target: float) -> JsonObject:
        return {
            "ip": ip,
            "device_id": ip,
            "value": target,
            "source": self.status(ip)["input"],
            "expected": self.status(ip)["volume"],
        }

    def step(self, ip: str, target: float) -> JsonObject:
        return step_volumes(self.c, [self.room(ip, target)])["rooms"][0]

    def values(self, ip: str) -> list:
        return [
            p["volume"]
            for i, p, _ in self.fake.mutations("main/setVolume")
            if i == ip and p
        ]

    def test_tap_both_extremes_limits_each_confirmed_step_and_rate(self) -> None:
        self.status(self.a)["volume"] = 20
        self.assertEqual(
            self.step(self.a, 100), {"ip": self.a, "volume": 25, "done": True}
        )
        self.clock += 0.199
        self.assertEqual(self.step(self.a, 100)["volume"], 25)
        self.assertEqual(self.values(self.a), [25])
        self.clock += 0.002
        self.assertEqual(self.step(self.a, 100)["volume"], 30)
        # Reverse before reaching the first target; subsequent requests only
        # follow the new absolute target.
        for value in (25, 20, 15, 10, 5, 0):
            self.clock += 0.201
            response = self.step(self.a, 0)
            self.assertEqual(response["volume"], value)
            self.assertTrue(response["done"])
        self.assertEqual(self.values(self.a), [25, 30, 25, 20, 15, 10, 5, 0])

    def test_master_batch_preserves_native_intervals_and_current_maxima(self) -> None:
        self.status(self.a).update(volume=20, max_volume=80)
        self.status(self.y).update(power="on", volume=14, max_volume=50)
        self.c.meta[self.a]["volume_range"] = {"min": 0, "max": 100, "step": 2}
        self.c.meta[self.y]["volume_range"] = {"min": 0, "max": 50, "step": 2}
        rooms = step_volumes(self.c, [self.room(self.a, 100), self.room(self.y, 100)])[
            "rooms"
        ]
        self.assertEqual([r["volume"] for r in rooms], [24, 16])
        for _ in range(18):
            self.clock += 0.201
            rooms = step_volumes(
                self.c, [self.room(self.a, 100), self.room(self.y, 100)]
            )["rooms"]
        self.assertEqual([r["volume"] for r in rooms], [80, 50])
        self.assertTrue(all(r["done"] for r in rooms))
        self.assertTrue(
            all(
                abs(a - b) <= 4
                for a, b in zip(
                    [20, *self.values(self.a)], self.values(self.a), strict=False
                )
            )
        )
        self.assertTrue(
            all(
                abs(a - b) <= 2.5
                for a, b in zip(
                    [14, *self.values(self.y)], self.values(self.y), strict=False
                )
            )
        )

    def test_negative_fractional_range_rounds_towards_safety(self) -> None:
        self.c.meta[self.a]["volume_range"] = {"min": -20, "max": 0, "step": 0.5}
        self.status(self.a).update(volume=-15.5, max_volume=-1)
        self.assertEqual(self.step(self.a, 0)["volume"], -15)
        self.clock += 0.201
        self.assertEqual(self.step(self.a, -20)["volume"], -15.5)

    def test_deliberate_drag_applies_absolute_targets_without_tap_delay(self) -> None:
        self.status(self.a)["volume"] = 20
        self.status(self.y).update(power="on", volume=10, max_volume=49)
        self.c.meta[self.y]["volume_range"] = {"min": 0, "max": 50, "step": 3}
        result = step_volumes(
            self.c, [self.room(self.a, 83), self.room(self.y, 100)], drag=True
        )["rooms"]
        self.assertEqual([r["volume"] for r in result], [83, 48])
        # A second deliberate drag target may be written as soon as the
        # first is confirmed; no artificial 200 ms delay or 5% cap.
        result = step_volumes(
            self.c, [self.room(self.a, 17), self.room(self.y, 12)], drag=True
        )["rooms"]
        self.assertEqual([r["volume"] for r in result], [17, 12])
        self.assertEqual(self.values(self.a), [83, 17])
        self.assertEqual(self.values(self.y), [48, 12])
        # Track taps still use the protective cadence and maximum delta.
        self.assertEqual(self.step(self.a, 100)["volume"], 17)
        self.clock += 0.201
        self.assertEqual(self.step(self.a, 100)["volume"], 22)

    def test_drag_does_not_override_external_volume_or_identity_change(self) -> None:
        self.status(self.a)["volume"] = 20
        request = self.room(self.a, 100)
        self.status(self.a)["volume"] = 21
        with self.assertRaisesRegex(Error, "Volume gewijzigd"):
            step_volumes(self.c, [request], drag=True)
        request = self.room(self.a, 100)
        self.fake.overrides[self.a, "system/getDeviceInfo"] = {
            "device_id": "replacement"
        }
        with self.assertRaisesRegex(Error, "Apparaat-ID gewijzigd"):
            step_volumes(self.c, [request], drag=True)
        self.assertFalse(self.fake.mutations("main/setVolume"))

    def test_native_step_larger_than_limit_never_jumps(self) -> None:
        self.c.meta[self.a]["volume_range"] = {"min": 0, "max": 10, "step": 2}
        self.status(self.a).update(volume=4, max_volume=10)
        with self.assertRaisesRegex(Error, "Volumestap te groot"):
            self.step(self.a, 10)
        self.assertEqual(self.values(self.a), [])

    def test_stale_volume_identity_power_and_source_preflight_whole_batch(self) -> None:
        request = [self.room(self.a, 90), self.room(self.b, 90)]
        self.status(self.b)["volume"] += 1
        with self.assertRaisesRegex(Error, "Volume gewijzigd"):
            step_volumes(self.c, request)
        request[1] = self.room(self.b, 90)
        self.status(self.b)["input"] = "spotify"
        with self.assertRaisesRegex(Error, "Spelerstatus gewijzigd"):
            step_volumes(self.c, request)
        request[1] = self.room(self.b, 90)
        self.status(self.b)["power"] = "standby"
        with self.assertRaisesRegex(Error, "Spelerstatus gewijzigd"):
            step_volumes(self.c, request)
        self.status(self.b)["power"] = "on"
        self.fake.overrides[self.b, "system/getDeviceInfo"] = {
            "device_id": "replacement"
        }
        with self.assertRaisesRegex(Error, "Apparaat-ID gewijzigd"):
            step_volumes(self.c, request)
        self.assertFalse(self.fake.mutations("main/setVolume"))

    def test_unconfirmed_step_is_not_retried_or_followed_by_other_room(self) -> None:
        self.fake.overrides[self.a, "main/setVolume"] = {"response_code": 0}
        with patch("home_audio.player_power.time.sleep", return_value=None):
            with self.assertRaisesRegex(Error, "Opdracht niet bevestigd"):
                step_volumes(self.c, [self.room(self.a, 90), self.room(self.b, 90)])
        self.assertEqual(len(self.values(self.a)), 1)
        self.assertEqual(self.values(self.b), [])

    def test_old_browser_device_volume_is_also_bounded(self) -> None:
        self.status(self.a)["volume"] = 20
        request = {"action": "device", "kind": "volume", "ip": self.a, "value": 100}
        self.c.dispatch(request)
        self.c.dispatch(request)
        self.assertEqual(self.values(self.a), [25])
        self.clock += 0.201
        self.c.dispatch(request)
        self.assertEqual(self.values(self.a), [25, 30])

    def test_http_endpoint_requires_token_and_returns_confirmed_volume(self) -> None:
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.c))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}"
        with urlopen(url + "/api/state") as response:
            token = json.load(response)["token"]
        data = json.dumps({"rooms": [self.room(self.a, 100)]}).encode()
        with self.assertRaises(HTTPError) as denied:
            urlopen(Request(url + "/api/volume-step", data=data))
        self.assertEqual(denied.exception.code, 403)
        with urlopen(
            Request(
                url + "/api/volume-step", data=data, headers={"X-Home-Token": token}
            )
        ) as response:
            result = json.load(response)
        self.assertEqual(result["rooms"], [{"ip": self.a, "volume": 30, "done": True}])
        data = json.dumps({"rooms": [self.room(self.a, 90)]}).encode()
        with self.assertRaises(HTTPError) as denied_drag:
            urlopen(Request(url + "/api/volume-drag", data=data))
        self.assertEqual(denied_drag.exception.code, 403)
        with urlopen(
            Request(
                url + "/api/volume-drag", data=data, headers={"X-Home-Token": token}
            )
        ) as response:
            result = json.load(response)
        self.assertEqual(result["rooms"], [{"ip": self.a, "volume": 90, "done": True}])
