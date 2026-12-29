"""Whole House and Resync derive and verify their scope on synthetic hardware."""

import unittest
from unittest.mock import patch

from home_audio.types import ZERO, Error, JsonObject
from server import Controller
from test_business import RecordedTransport


class DashboardGroupTests(unittest.TestCase):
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

    def command(self, kind: str, **extra: object) -> JsonObject:
        state = self.c.state()
        plan = state["group_shortcuts"][kind]
        return {
            "action": kind,
            "leader": plan["leader"],
            "source": plan["source"],
            "power_context": state["power_context"],
            **extra,
        }

    def writes(self) -> list[tuple[str, str]]:
        return [
            (ip, path)
            for ip, path, _, _ in self.fake.calls
            if "/set" in path or "/start" in path
        ]

    def test_whole_house_uses_actual_leader_not_configured_main(self) -> None:
        self.status(self.y).update(power="on", input="spotify")
        self.fake.demo.devices[self.y]["spotify_playback"] = "pause"
        self.dist(self.b).update(role="client", group_id="B" * 32, client_list=[])
        volumes = {ip: self.status(ip)["volume"] for ip in self.fake.demo.devices}
        state = self.c.state()
        self.assertEqual(state["group_shortcuts"]["whole"]["leader"], self.y)
        self.assertEqual(state["group_shortcuts"]["active_leader"], self.y)
        self.fake.calls.clear()
        self.c.dispatch(self.command("whole", peers=[self.a]))  # browser peers ignored
        self.assertEqual(self.dist(self.y)["role"], "server")
        self.assertTrue(all(self.status(ip)["power"] == "on" for ip in volumes))
        self.assertEqual({ip: self.status(ip)["volume"] for ip in volumes}, volumes)
        self.assertLess(
            self.writes().index((self.b, "dist/setClientInfo")),
            self.writes().index((self.b, "main/setPower")),
        )
        self.assertEqual(self.fake.mutations("netusb/setPlayback"), [])
        self.assertEqual(self.fake.mutations("main/setInput"), [])
        self.assertEqual(self.fake.mutations("main/setVolume"), [])
        self.assertTrue(self.c.state()["group_shortcuts"]["whole"]["active"])
        gid = self.dist(self.y)["group_id"]
        self.fake.calls.clear()
        self.c.dispatch(self.command("whole"))
        self.assertEqual(gid, self.dist(self.y)["group_id"])
        self.assertEqual(self.writes(), [])

    def test_whole_house_from_standby_uses_saved_first_eligible_leader(self) -> None:
        self.status(self.a)["input"] = "airplay"
        command = self.command("whole")
        self.assertEqual(command["leader"], self.b)
        self.c.dispatch(command)
        self.assertEqual(self.dist(self.b)["role"], "server")
        self.assertEqual(self.status(self.b)["input"], "net_radio")

    def test_resync_preserves_group_source_name_and_unrelated_dormant_room(
        self,
    ) -> None:
        self.c.group(self.b, [self.y], name="Evening")
        self.status(self.b)["input"] = "spotify"
        self.fake.demo.devices[self.b]["spotify_playback"] = "pause"
        self.dist(self.z).update(role="client", group_id="C" * 32, client_list=[])
        gid = self.dist(self.b)["group_id"]
        self.fake.calls.clear()
        self.c.dispatch(self.command("resync", peers=[self.r, self.z]))
        self.assertNotEqual(self.dist(self.b)["group_id"], gid)
        self.assertEqual(self.dist(self.b)["group_name"], "Evening")
        self.assertEqual(self.dist(self.y)["group_id"], self.dist(self.b)["group_id"])
        self.assertEqual(self.dist(self.z)["group_id"], "C" * 32)
        self.assertEqual(self.dist(self.a)["group_id"], ZERO)
        self.assertEqual(self.status(self.r)["power"], "standby")
        self.assertTrue(all(ip in (self.b, self.y) for ip, _ in self.writes()))
        self.assertEqual(self.fake.mutations("netusb/setPlayback"), [])
        self.assertEqual(self.fake.mutations("main/setVolume"), [])

    def test_airplay_competing_sources_incompatible_and_stale_refuse_before_write(
        self,
    ) -> None:
        self.status(self.a).update(power="on", input="airplay")
        self.assertIsNone(self.c.state()["group_shortcuts"]["whole"])
        self.status(self.a)["input"] = "net_radio"
        command = self.command("whole")
        self.status(self.b)["power"] = "on"
        self.assertIsNone(self.c.state()["group_shortcuts"]["whole"])
        with self.assertRaisesRegex(Error, "Spelerstatus gewijzigd"):
            self.c.dispatch(command)
        self.status(self.b)["power"] = "standby"
        self.fake.demo.devices[self.r]["inputs"].remove("mc_link")
        with self.assertRaisesRegex(Error, "Bron niet beschikbaar"):
            self.c.dispatch(command)
        self.assertEqual(self.writes(), [])

    def test_failed_power_or_group_write_is_not_repeated_or_followed_by_playback(
        self,
    ) -> None:
        self.status(self.a)["power"] = "on"
        command = self.command("whole")
        self.fake.overrides[self.b, "main/setPower"] = {"response_code": 0}
        with self.assertRaisesRegex(Error, "Opdracht niet bevestigd"):
            self.c.dispatch(command)
        # All independent peers were attempted once, but no link or playback
        # was attempted. Simulate manual shutdown before the next scenario.
        self.assertCountEqual(
            self.writes(),
            [(ip, "main/setPower") for ip in (self.b, self.r, self.y, self.z)],
        )
        self.fake.overrides.clear()
        for ip in (self.b, self.r, self.y, self.z):
            self.status(ip)["power"] = "standby"
        command = self.command("whole")
        self.fake.overrides[self.b, "dist/setClientInfo"] = Error("test failure")
        self.fake.calls.clear()
        with self.assertRaisesRegex(Error, "test failure"):
            self.c.dispatch(command)
        self.assertEqual(len(self.fake.mutations("dist/setClientInfo")), 1)
        self.assertEqual(self.fake.mutations("dist/startDistribution"), [])
        self.assertEqual(self.fake.mutations("netusb/setPlayback"), [])

    def test_resync_does_not_touch_separate_standby_distribution(self) -> None:
        self.c.group(self.a, [self.r], name="Sleeping group")
        self.status(self.a)["power"] = "standby"
        self.status(self.r)["power"] = "standby"
        self.c.group(self.b, [self.y], name="Active group")
        gid = self.dist(self.a)["group_id"]
        self.fake.calls.clear()
        self.c.dispatch(self.command("resync"))
        self.assertEqual(self.dist(self.a)["group_id"], gid)
        self.assertEqual(self.dist(self.r)["group_id"], gid)
        self.assertTrue(all(ip in (self.b, self.y) for ip, _ in self.writes()))
        self.assertEqual(
            self.fake.mutations("dist/startDistribution"), [(self.b, {"num": 2}, None)]
        )

    def test_resync_wakes_target_that_enters_standby_during_detach(self) -> None:
        self.c.group(self.b, [self.y], name="Active group")
        command = self.command("resync")
        original = self.fake

        def standby_on_clear(
            ip: str,
            path: str,
            params: JsonObject | None = None,
            body: JsonObject | None = None,
        ) -> JsonObject:
            response = original(ip, path, params, body)
            if (
                ip == self.y
                and path == "dist/setClientInfo"
                and body
                and not body.get("group_id")
            ):
                self.status(ip)["power"] = "standby"
            return response

        self.c.api = standby_on_clear
        self.fake.calls.clear()
        self.c.dispatch(command)
        self.assertEqual(self.status(self.y)["power"], "on")
        self.assertIn((self.y, "main/setPower"), self.writes())
        self.assertEqual(self.dist(self.b)["group_id"], self.dist(self.y)["group_id"])

    def test_group_readback_failure_reports_without_repeating_mutations(self) -> None:
        self.status(self.a)["power"] = "on"
        command = self.command("whole")
        # A receiver acknowledges a client write but does not apply the group ID.
        self.fake.overrides[self.b, "dist/setClientInfo"] = {"response_code": 0}
        self.fake.calls.clear()
        with self.assertRaisesRegex(Error, "MusicCast-topologie niet bevestigd"):
            self.c.dispatch(command)
        self.assertEqual(self.writes().count((self.b, "dist/setClientInfo")), 1)
        self.assertEqual(len(self.fake.mutations("dist/startDistribution")), 1)
        self.assertEqual(self.fake.mutations("netusb/setPlayback"), [])

    def test_direct_wrong_leader_or_stale_source_does_not_mutate(self) -> None:
        self.status(self.a)["power"] = "on"
        command = self.command("whole")
        for change in (
            {"leader": self.b},
            {"source": "spotify"},
            {"power_context": None},
        ):
            with self.assertRaisesRegex(Error, "Spelerstatus gewijzigd"):
                self.c.dispatch({**command, **change})
        self.assertEqual(self.writes(), [])
