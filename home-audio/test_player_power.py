"""Automatic player lifecycle: synthetic Yamaha command traces only."""

import unittest
from unittest.mock import patch

from home_audio.types import ZERO, Error, JsonObject
from server import Controller
from test_business import RecordedTransport


class PlayerPowerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.c = Controller(True)
        self.fake = RecordedTransport()
        self.c.api = self.fake
        self.a, self.b, self.r, self.y, self.z = self.fake.demo.devices
        self.c.state()
        for d in self.fake.demo.devices.values():
            d["status"]["power"] = "standby"
        self.fake.calls.clear()
        sleeper = patch("home_audio.player_power.time.sleep", return_value=None)
        sleeper.start()
        self.addCleanup(sleeper.stop)

    def status(self, ip: str) -> JsonObject:
        return self.fake.demo.devices[ip]["status"]

    def dist(self, ip: str) -> JsonObject:
        return self.fake.demo.devices[ip]["dist"]

    def power(self, ip: str, desired: str) -> str:
        return self.c.dispatch(
            {
                "action": "device",
                "kind": "power",
                "ip": ip,
                "value": desired,
                "power_context": self.c.state()["power_context"],
            }
        )

    def writes(self) -> list[tuple[str, str]]:
        return [
            (ip, path)
            for ip, path, _, _ in self.fake.calls
            if "/set" in path or "/start" in path
        ]

    def test_mute_linked_follower_is_independent_and_confirmed(self) -> None:
        self.power(self.a, "on")
        self.power(self.b, "on")
        self.fake.calls.clear()
        command = {
            "action": "device",
            "kind": "mute",
            "ip": self.b,
            "value": True,
            "device_id": self.b,
        }
        self.c.dispatch(command)
        self.assertTrue(self.status(self.b)["mute"])
        self.assertFalse(self.status(self.a)["mute"])
        self.assertEqual(self.writes(), [(self.b, "main/setMute")])
        self.fake.calls.clear()
        self.c.dispatch(command)
        self.assertEqual(self.writes(), [])

    def test_mute_rejects_standby_wrong_identity_and_unconfirmed_write(self) -> None:
        command = {
            "action": "device",
            "kind": "mute",
            "ip": self.a,
            "value": True,
            "device_id": self.a,
        }
        with self.assertRaisesRegex(Error, "Dempen niet beschikbaar"):
            self.c.dispatch(command)
        self.status(self.a)["power"] = "on"
        with self.assertRaisesRegex(Error, "Apparaat-ID"):
            self.c.dispatch({**command, "device_id": self.b})
        self.assertEqual(self.writes(), [])
        self.fake.overrides[self.a, "main/setMute"] = {"response_code": 0}
        with self.assertRaisesRegex(Error, "Opdracht niet bevestigd"):
            self.c.dispatch(command)
        self.assertEqual(self.writes(), [(self.a, "main/setMute")])

    def test_quarter_range_and_multiple_follower_lifecycle(self) -> None:
        self.status(self.a)["max_volume"] = 80
        self.power(self.a, "on")
        self.assertEqual(self.status(self.a)["volume"], 20)
        self.assertEqual(
            self.writes(), [(self.a, "main/setPower"), (self.a, "main/setVolume")]
        )
        self.status(self.a)["volume"] = 32
        self.power(self.y, "on")
        self.assertEqual(self.status(self.y)["volume"], 20)
        self.assertEqual(self.status(self.a)["volume"], 32)
        gid = self.dist(self.a)["group_id"]
        self.power(self.z, "on")
        self.assertEqual(self.status(self.z)["volume"], 20)
        self.assertEqual(self.dist(self.z)["group_id"], gid)
        self.fake.calls.clear()
        self.power(self.y, "standby")
        self.assertEqual(
            self.writes(),
            [
                (self.y, "dist/setClientInfo"),
                (self.a, "dist/setServerInfo"),
                (self.a, "dist/startDistribution"),
                (self.a, "dist/setGroupName"),
                (self.y, "main/setPower"),
            ],
        )
        self.assertEqual(self.status(self.y)["volume"], 20)
        self.assertEqual(self.dist(self.z)["group_id"], gid)
        self.assertEqual(self.status(self.a)["power"], "on")
        self.assertEqual(self.status(self.z)["power"], "on")

    def test_nonzero_minimum_and_step_respect_current_maximum(self) -> None:
        features = self.fake.demo(self.b, "system/getFeatures")
        features["zone"][0]["range_step"] = [
            {"id": "volume", "min": -20, "max": 80, "step": 7}
        ]
        self.fake.overrides[self.b, "system/getFeatures"] = features
        self.status(self.b).update(max_volume=43, volume=0)
        self.power(self.b, "on")
        self.assertEqual(self.status(self.b)["volume"], -6)
        self.assertEqual(
            self.fake.mutations("main/setVolume"), [(self.b, {"volume": -6}, None)]
        )

    def test_missing_link_server_capability_is_not_assumed(self) -> None:
        features = self.fake.demo(self.a, "system/getFeatures")
        del features["distribution"]
        self.fake.overrides[self.a, "system/getFeatures"] = features
        self.status(self.a)["power"] = "on"
        with self.assertRaisesRegex(Error, "Automatisch koppelen"):
            self.power(self.b, "on")
        self.assertEqual(self.writes(), [])

    def test_leader_off_only_affects_its_group(self) -> None:
        self.power(self.a, "on")
        self.power(self.b, "on")
        self.status(self.r)["power"] = "on"
        self.fake.calls.clear()
        self.power(self.a, "standby")
        self.assertEqual(self.status(self.r)["power"], "on")
        self.assertEqual(self.status(self.a)["power"], "standby")
        self.assertEqual(self.status(self.b)["power"], "standby")
        self.assertEqual(self.dist(self.a)["group_id"], ZERO)
        self.assertEqual(self.dist(self.b)["group_id"], ZERO)
        self.assertEqual(
            self.writes(),
            [
                (self.b, "dist/setClientInfo"),
                (self.a, "dist/setServerInfo"),
                (self.a, "dist/setGroupName"),
                (self.a, "main/setPower"),
                (self.b, "main/setPower"),
            ],
        )

    def test_targeted_dormant_client_is_cleared_unrelated_one_is_untouched(
        self,
    ) -> None:
        for ip, gid in ((self.b, "A" * 32), (self.r, "B" * 32)):
            self.dist(ip).update(role="client", group_id=gid)
        self.status(self.b)["volume"] = 20
        self.power(self.b, "on")
        self.assertEqual(
            self.writes()[:3],
            [
                (self.b, "dist/setClientInfo"),
                (self.b, "main/setPower"),
                (self.b, "main/setVolume"),
            ],
        )
        self.assertEqual(self.dist(self.r)["group_id"], "B" * 32)
        self.assertEqual(self.status(self.r)["power"], "standby")
        self.assertEqual(self.dist(self.b)["group_id"], ZERO)

    def test_stale_context_and_ambiguous_live_group_rejected_before_write(self) -> None:
        observed = self.c.state()["power_context"]
        self.status(self.a)["power"] = "on"
        with self.assertRaisesRegex(Error, "Spelerstatus gewijzigd"):
            self.c.dispatch(
                {
                    "action": "device",
                    "kind": "power",
                    "ip": self.b,
                    "value": "on",
                    "power_context": observed,
                }
            )
        self.status(self.b)["power"] = "on"
        with self.assertRaisesRegex(Error, "Meerdere actieve bronnen"):
            self.power(self.y, "on")
        self.assertEqual(self.writes(), [])

    def test_airplay_and_incompatible_receiver_rejected_before_write(self) -> None:
        self.status(self.a).update(power="on", input="airplay")
        with self.assertRaisesRegex(Error, "Automatisch koppelen"):
            self.power(self.b, "on")
        self.status(self.a)["input"] = "net_radio"
        self.fake.demo.devices[self.b]["inputs"].remove("mc_link")
        with self.assertRaisesRegex(Error, "Automatisch koppelen"):
            self.power(self.b, "on")
        self.assertEqual(self.writes(), [])

    def test_identity_change_and_unrecognized_group_rejected_before_write(self) -> None:
        self.fake.overrides[self.z, "system/getDeviceInfo"] = {
            "device_id": "replacement"
        }
        with self.assertRaisesRegex(Error, "Apparaat-ID gewijzigd"):
            self.power(self.b, "on")
        del self.fake.overrides[self.z, "system/getDeviceInfo"]
        self.dist(self.z).update(
            role="server", group_id="A" * 32, client_list=["192.168.99.97"]
        )
        with self.assertRaisesRegex(Error, "topologie niet bevestigd"):
            self.power(self.b, "on")
        self.assertEqual(self.writes(), [])

    def test_slow_soundbar_wake_waits_before_volume_and_link(self) -> None:
        self.status(self.a).update(power="on", volume=40)
        polls = 0
        ready = False

        def sleep(seconds: float) -> None:
            nonlocal ready
            if seconds == 2:
                self.assertGreaterEqual(polls, 7)
                ready = True

        def delayed(
            ip: str,
            path: str,
            params: JsonObject | None = None,
            body: JsonObject | None = None,
        ) -> JsonObject:
            nonlocal polls
            result = self.fake(ip, path, params, body)
            if ip == self.y and path == "main/getStatus" and result["power"] == "on":
                polls += 1
                if polls <= 6:
                    return {**result, "power": "standby"}
            if path in ("main/setVolume", "dist/setClientInfo"):
                self.assertTrue(ready, "command before soundbar startup grace")
            return result

        self.c.api = delayed
        with patch("home_audio.player_power.time.sleep", side_effect=sleep):
            self.power(self.y, "on")
        self.assertTrue(ready)
        self.assertEqual(
            self.fake.mutations("main/setPower"), [(self.y, {"power": "on"}, None)]
        )
        self.assertEqual(self.status(self.y)["volume"], 20)
        self.assertEqual(self.dist(self.y)["group_id"], self.dist(self.a)["group_id"])
        self.assertEqual(self.status(self.a)["volume"], 40)

    def test_already_matching_volume_does_not_send_redundant_write(self) -> None:
        self.status(self.a).update(power="on", volume=50)
        self.status(self.y)["volume"] = 25
        self.power(self.y, "on")
        self.assertEqual(self.fake.mutations("main/setVolume"), [])
        self.assertNotEqual(self.dist(self.y)["group_id"], ZERO)

    def test_physical_activation_during_volume_write_prevents_link(self) -> None:
        self.status(self.a).update(power="on", volume=40)

        def changed(
            ip: str,
            path: str,
            params: JsonObject | None = None,
            body: JsonObject | None = None,
        ) -> JsonObject:
            result = self.fake(ip, path, params, body)
            if ip == self.y and path == "main/setVolume":
                self.status(self.z).update(power="on", input="tv")
            return result

        self.c.api = changed
        with self.assertRaisesRegex(Error, "topologie niet bevestigd"):
            self.power(self.y, "on")
        self.assertEqual(
            self.writes(), [(self.y, "main/setPower"), (self.y, "main/setVolume")]
        )
        self.assertEqual(self.status(self.z)["power"], "on")

    def test_unconfirmed_wake_stops_before_volume_and_link(self) -> None:
        self.status(self.a)["power"] = "on"
        self.fake.overrides[self.b, "main/setPower"] = {"response_code": 0}
        with self.assertRaisesRegex(Error, "Opdracht niet bevestigd"):
            self.power(self.b, "on")
        self.assertEqual(self.writes(), [(self.b, "main/setPower")])

    def test_unconfirmed_unlink_stops_before_standby(self) -> None:
        self.power(self.a, "on")
        self.power(self.b, "on")
        self.fake.calls.clear()
        self.fake.overrides[self.b, "dist/setClientInfo"] = {"response_code": 0}
        with self.assertRaisesRegex(Error, "topologie niet bevestigd"):
            self.power(self.b, "standby")
        self.assertEqual(
            self.writes(),
            [(self.b, "dist/setClientInfo"), (self.a, "dist/setServerInfo")],
        )
        self.assertEqual(self.status(self.b)["power"], "on")

    def test_rejected_link_not_retried_and_no_unrelated_write(self) -> None:
        self.power(self.a, "on")
        self.fake.calls.clear()
        self.status(self.b)["volume"] = 20
        self.fake.overrides[self.b, "dist/setClientInfo"] = Error("synthetic failure")
        with self.assertRaisesRegex(Error, "synthetic failure"):
            self.power(self.b, "on")
        self.assertEqual(
            self.writes(),
            [
                (self.b, "main/setPower"),
                (self.b, "main/setVolume"),
                (self.b, "dist/setClientInfo"),
            ],
        )

    def test_all_standby_group_detaches_before_single_wake(self) -> None:
        self.power(self.a, "on")
        self.power(self.b, "on")
        self.status(self.a)["power"] = "standby"
        self.status(self.b)["power"] = "standby"
        self.fake.calls.clear()
        self.power(self.b, "on")
        self.assertEqual(
            self.writes()[:3],
            [
                (self.b, "dist/setClientInfo"),
                (self.a, "dist/setServerInfo"),
                (self.a, "dist/setGroupName"),
            ],
        )
        self.assertEqual(self.status(self.a)["power"], "standby")
        self.assertEqual(self.status(self.b)["volume"], 25)
