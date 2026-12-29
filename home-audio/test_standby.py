"""Verified standby/resume using synthetic Yamaha transport and isolated config."""

import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from home_audio.types import ZERO, Error, JsonObject
from server import Controller
from test_business import RecordedTransport


class StandbyTests(unittest.TestCase):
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

    def state(self) -> JsonObject:
        return self.c.state()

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
                "power_context": self.state()["power_context"],
            }
        )

    def toggle(self) -> str:
        return self.c.dispatch(
            {
                "action": "dashboard_power",
                "dashboard_context": self.state()["dashboard_context"],
            }
        )

    def writes(self) -> list[tuple[str, str]]:
        return [
            (ip, path)
            for ip, path, _, _ in self.fake.calls
            if "/set" in path or "/start" in path
        ]

    def save_preset(self, slot: str, volume: float = 33) -> None:
        self.c.dispatch(
            {
                "action": "save_preset",
                "preset": {
                    "id": slot,
                    "name": slot,
                    "icon": "music",
                    "rooms": [
                        {"device_id": self.a, "source": "net_radio", "volume": volume},
                        {"device_id": self.b, "source": ""},
                    ],
                },
            }
        )

    def test_preset_leader_ready_before_parallel_followers(self) -> None:
        self.save_preset("preset_1")
        preset = self.c.cfg.get("presets", [])[0]
        preset["rooms"].append({"device_id": self.y, "source": "", "volume": 35})
        preset["rooms"][1]["volume"] = 35
        self.status(self.a)["input"] = "spotify"
        self.status(self.b)["volume"] = self.status(self.y)["volume"] = 10
        waking = threading.Barrier(2, timeout=3)
        preparing = threading.Barrier(2, timeout=3)

        def traced(
            ip: str,
            path: str,
            params: JsonObject | None = None,
            body: JsonObject | None = None,
        ) -> JsonObject:
            if ip in (self.b, self.y):
                if path == "main/setPower" and params == {"power": "on"}:
                    self.assertEqual(self.status(self.a)["power"], "on")
                    self.assertEqual(self.status(self.a)["input"], "net_radio")
                    waking.wait()
                elif path == "main/setVolume":
                    preparing.wait()
            if path == "dist/setClientInfo":
                self.assertEqual(preparing.n_waiting, 0)
                self.assertEqual(self.status(self.b)["power"], "on")
                self.assertEqual(self.status(self.y)["power"], "on")
            return self.fake(ip, path, params, body)

        self.c.api = traced
        self.c.dispatch({"action": "activate_preset", "id": "preset_1"})
        self.assertEqual(self.dist(self.a)["group_id"], self.dist(self.y)["group_id"])
        self.assertNotEqual(self.dist(self.y)["group_id"], ZERO)

    def test_failed_leader_standby_still_joins_parallel_follower_shutdown(self) -> None:
        self.power(self.a, "on")
        self.power(self.b, "on")
        self.power(self.y, "on")
        self.fake.calls.clear()
        self.fake.overrides[self.a, "main/setPower"] = Error("leader failure")
        reached = threading.Barrier(2, timeout=3)

        def traced(
            ip: str,
            path: str,
            params: JsonObject | None = None,
            body: JsonObject | None = None,
        ) -> JsonObject:
            if path == "main/setPower" and ip in (self.b, self.y):
                self.assertIn(
                    (self.a, {"power": "standby"}, None),
                    self.fake.mutations("main/setPower"),
                )
                reached.wait()
            return self.fake(ip, path, params, body)

        self.c.api = traced
        with self.assertRaisesRegex(Error, "leader failure"):
            self.toggle()
        self.assertEqual(self.status(self.a)["power"], "on")
        self.assertEqual(self.status(self.b)["power"], "standby")
        self.assertEqual(self.status(self.y)["power"], "standby")
        self.assertCountEqual(
            self.fake.mutations("main/setPower"),
            [(ip, {"power": "standby"}, None) for ip in (self.a, self.b, self.y)],
        )
        self.assertNotIn("standby_selection", self.c.cfg)

    def test_leader_preparation_failure_never_wakes_followers(self) -> None:
        self.save_preset("preset_1")
        self.status(self.a)["input"] = "spotify"
        self.fake.overrides[self.a, "main/setInput"] = Error("leader source failure")
        with self.assertRaisesRegex(Error, "leader source failure"):
            self.c.dispatch({"action": "activate_preset", "id": "preset_1"})
        self.assertEqual(self.status(self.b)["power"], "standby")
        self.assertEqual(self.fake.mutations("dist/setClientInfo"), [])

    def test_idle_without_selection_never_writes(self) -> None:
        self.assertFalse(self.state()["dashboard_power_available"])
        with self.assertRaisesRegex(Error, "Geen geldige luisterselectie"):
            self.toggle()
        self.assertEqual(self.writes(), [])

    def test_manual_group_round_trip_and_polling_never_wakes(self) -> None:
        self.power(self.a, "on")
        self.power(self.b, "on")
        self.status(self.a)["volume"] = 42
        self.toggle()
        self.assertEqual(
            self.c.cfg.get("standby_selection"),
            {
                "kind": "manual",
                "rooms": [
                    {"device_id": self.a, "source": "net_radio"},
                    {"device_id": self.b, "source": ""},
                ],
            },
        )
        self.assertTrue(self.state()["dashboard_power_available"])
        self.fake.calls.clear()
        for _ in range(3):
            self.state()
        self.assertEqual(self.writes(), [])
        self.toggle()
        self.assertEqual(self.status(self.a)["power"], "on")
        self.assertEqual(self.status(self.a)["volume"], 42)
        self.assertEqual(self.dist(self.b)["group_id"], self.dist(self.a)["group_id"])
        self.assertNotEqual(self.dist(self.a)["group_id"], ZERO)
        self.assertFalse(self.fake.mutations("main/setVolume"))
        self.assertEqual(self.status(self.r)["power"], "standby")

    def test_selected_saved_preset_persists_across_restart(self) -> None:
        self.save_preset("preset_1", 15)
        self.save_preset("preset_2", 34)
        self.c.dispatch({"action": "activate_preset", "id": "preset_2"})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            # Persist only synthetic names and IDs, through normal server save().
            self.c.demo = False
            self.c.config = path
            self.toggle()
            selection = json.loads(path.read_text())["standby_selection"]
            self.assertEqual(selection["preset"]["id"], "preset_2")
            self.c = Controller(False, path)
            self.c.api = self.fake
            self.assertTrue(self.state()["dashboard_power_available"])
            self.status(self.a)["volume"] = 20
            self.toggle()
            self.assertEqual(self.status(self.a)["volume"], 34)
            self.toggle()
            self.assertEqual(self.c.cfg.get("standby_selection"), selection)

    def test_edited_or_deleted_preset_not_resumed(self) -> None:
        self.save_preset("preset_1")
        self.c.dispatch({"action": "activate_preset", "id": "preset_1"})
        self.toggle()
        observed = self.state()["dashboard_context"]
        self.save_preset("preset_1", 17)
        self.fake.calls.clear()
        self.assertFalse(self.state()["dashboard_power_available"])
        with self.assertRaisesRegex(Error, "Spelerstatus gewijzigd"):
            self.c.dispatch(
                {"action": "dashboard_power", "dashboard_context": observed}
            )
        with self.assertRaisesRegex(Error, "Geen geldige luisterselectie"):
            self.toggle()
        self.c.dispatch({"action": "delete_preset", "id": "preset_1"})
        self.assertFalse(self.state()["dashboard_power_available"])
        self.assertEqual(self.writes(), [])

    def test_vinyl_pair_and_main_only_restore_without_digital_link(self) -> None:
        for satellite in (self.b, ""):
            with self.subTest(satellite=satellite):
                self.c.cfg["satellite"] = satellite
                self.c.dispatch({"action": "vinyl"})
                self.toggle()
                ids = [self.a] + ([satellite] if satellite else [])
                self.assertEqual(
                    self.c.cfg.get("standby_selection"), {"kind": "vinyl", "ids": ids}
                )
                self.toggle()
                self.assertEqual(self.status(self.a)["input"], "phono")
                self.assertTrue(all(self.status(ip)["power"] == "on" for ip in ids))
                self.assertTrue(all(self.dist(ip)["group_id"] == ZERO for ip in ids))
                self.toggle()

    def test_vinyl_selection_requires_original_assignments(self) -> None:
        self.c.dispatch({"action": "vinyl"})
        self.toggle()
        self.c.cfg["satellite"] = self.r
        self.fake.calls.clear()
        self.assertFalse(self.state()["dashboard_power_available"])
        with self.assertRaisesRegex(Error, "Geen geldige luisterselectie"):
            self.toggle()
        self.assertEqual(self.writes(), [])

    def test_player_leader_off_captures_verified_scope(self) -> None:
        self.power(self.a, "on")
        self.power(self.b, "on")
        self.power(self.a, "standby")
        self.assertTrue(self.state()["dashboard_power_available"])
        self.toggle()
        self.assertEqual(self.status(self.b)["power"], "on")

    def test_resume_rejects_identity_and_capability_before_wake(self) -> None:
        self.power(self.a, "on")
        self.power(self.b, "on")
        self.toggle()
        self.fake.calls.clear()
        self.fake.overrides[self.r, "system/getDeviceInfo"] = {
            "device_id": "replacement"
        }
        with self.assertRaisesRegex(Error, "Apparaat-ID gewijzigd"):
            self.toggle()
        del self.fake.overrides[self.r, "system/getDeviceInfo"]
        self.fake.demo.devices[self.b]["inputs"].remove("mc_link")
        with self.assertRaisesRegex(Error, "Geen geldige luisterselectie"):
            self.toggle()
        self.assertEqual(self.writes(), [])

    def test_dormant_clients_release_only_selected_on_resume(self) -> None:
        self.power(self.a, "on")
        self.power(self.b, "on")
        self.toggle()
        self.dist(self.b).update(role="client", group_id="A" * 32)
        self.dist(self.r).update(role="client", group_id="B" * 32)
        self.fake.calls.clear()
        self.toggle()
        self.assertEqual(self.writes()[0], (self.b, "dist/setClientInfo"))
        self.assertEqual(self.dist(self.r)["group_id"], "B" * 32)
        self.assertEqual(self.status(self.r)["power"], "standby")

    def test_ambiguous_matching_presets_do_not_guess_starting_volumes(self) -> None:
        self.save_preset("preset_1", 15)
        self.save_preset("preset_2", 34)
        self.power(self.a, "on")
        self.power(self.b, "on")
        self.toggle()
        self.assertEqual(self.c.cfg.get("standby_selection", {}).get("kind"), "manual")
        self.fake.calls.clear()
        self.toggle()
        self.assertFalse(self.fake.mutations("main/setVolume"))

    def test_external_airplay_standby_does_not_create_resume_selection(self) -> None:
        self.power(self.a, "on")
        self.toggle()
        self.power(self.a, "on")
        self.status(self.a)["input"] = "airplay"
        self.toggle()
        self.assertNotIn("standby_selection", self.c.cfg)
        self.assertFalse(self.state()["dashboard_power_available"])

    def test_config_save_error_does_not_report_persisted_selection(self) -> None:
        self.power(self.a, "on")
        with patch.object(self.c, "save", side_effect=OSError("synthetic disk error")):
            with self.assertRaisesRegex(
                Error, "Luisterselectie kon niet worden opgeslagen"
            ):
                self.toggle()
        self.assertEqual(self.status(self.a)["power"], "standby")
        self.assertNotIn("standby_selection", self.c.cfg)

    def inconsistent(self) -> None:
        self.status(self.a).update(power="on", input="net_radio")
        self.status(self.b).update(power="on", input="mc_link")
        self.dist(self.a).update(
            role="server",
            group_id="A" * 32,
            client_list=[{"ip_address": self.b}, {"ip_address": "192.168.99.97"}],
        )
        self.dist(self.b).update(role="client", group_id="B" * 32)
        self.fake.calls.clear()

    def test_external_inconsistent_topology_all_off_recovers_without_resume(
        self,
    ) -> None:
        self.power(self.a, "on")
        self.toggle()
        self.inconsistent()
        for _ in range(2):
            snapshot = self.state()
            self.assertTrue(snapshot["dashboard_power_available"])
            self.assertTrue(snapshot["dashboard_recovery_required"])
            self.assertIsNone(snapshot["source_menus"])
        self.assertEqual(self.writes(), [])
        self.toggle()
        self.assertTrue(
            all(self.status(ip)["power"] == "standby" for ip in self.fake.demo.devices)
        )
        self.assertTrue(
            all(self.dist(ip)["group_id"] == ZERO for ip in self.fake.demo.devices)
        )
        self.assertNotIn("standby_selection", self.c.cfg)
        self.assertFalse(self.state()["dashboard_power_available"])
        self.assertFalse(self.state()["dashboard_recovery_required"])
        self.assertEqual(
            self.fake.mutations("dist/setServerInfo"),
            [(self.a, None, {"group_id": ""})],
        )
        self.assertEqual(
            self.fake.mutations("dist/setClientInfo"),
            [(self.b, None, {"group_id": "", "zone": ["main"]})],
        )
        self.assertTrue(
            all(ip in self.c.cfg["devices"] for ip, _, _, _ in self.fake.calls)
        )
        self.assertFalse(self.fake.mutations("main/setVolume"))
        self.assertFalse(self.fake.mutations("main/setInput"))

    def test_all_standby_with_invalid_group_is_recovery_not_resume(self) -> None:
        self.inconsistent()
        self.status(self.a)["power"] = self.status(self.b)["power"] = "standby"
        self.assertTrue(self.state()["dashboard_power_available"])
        self.toggle()
        self.assertFalse(self.state()["dashboard_recovery_required"])
        self.assertFalse(self.fake.mutations("main/setPower"))

    def test_external_inconsistent_topology_preset_recovers_before_activation(
        self,
    ) -> None:
        self.save_preset("preset_1")
        self.inconsistent()
        self.c.dispatch({"action": "activate_preset", "id": "preset_1"})
        power = self.fake.mutations("main/setPower")
        self.assertEqual(
            power[:2],
            [
                (self.a, {"power": "standby"}, None),
                (self.b, {"power": "standby"}, None),
            ],
        )
        self.assertEqual(
            power[2:],
            [(self.a, {"power": "on"}, None), (self.b, {"power": "on"}, None)],
        )
        self.assertEqual(self.dist(self.a)["group_id"], self.dist(self.b)["group_id"])
        self.assertNotEqual(self.dist(self.a)["group_id"], ZERO)
        self.assertFalse(self.state()["dashboard_recovery_required"])
        self.assertTrue(
            all(
                self.status(ip)["power"] == "standby" for ip in (self.r, self.y, self.z)
            )
        )
        writes = self.writes()
        self.assertLess(
            writes.index((self.a, "dist/setServerInfo")),
            writes.index((self.a, "main/setPower")),
        )

    def test_failed_clear_still_powers_down_and_never_activates_preset(self) -> None:
        self.save_preset("preset_1")
        self.inconsistent()
        self.fake.overrides[self.a, "dist/setServerInfo"] = Error("Yamaha-code 4")
        with self.assertRaisesRegex(Error, "MusicCast-herstel niet voltooid"):
            self.c.dispatch({"action": "activate_preset", "id": "preset_1"})
        self.assertTrue(
            all(self.status(ip)["power"] == "standby" for ip in self.fake.demo.devices)
        )
        self.assertFalse(self.fake.mutations("main/setVolume"))
        self.assertFalse(self.fake.mutations("main/setInput"))
        self.assertFalse(self.fake.mutations("dist/startDistribution"))
        self.assertTrue(self.state()["dashboard_power_available"])
        del self.fake.overrides[self.a, "dist/setServerInfo"]
        self.toggle()
        self.assertFalse(self.state()["dashboard_recovery_required"])

    def test_missing_distribution_all_off_attempts_verified_standby(self) -> None:
        self.inconsistent()
        self.fake.overrides[self.a, "dist/getDistributionInfo"] = Error("Yamaha-code 4")
        self.assertTrue(self.state()["dashboard_power_available"])
        with self.assertRaisesRegex(Error, "MusicCast-herstel niet voltooid"):
            self.toggle()
        self.assertTrue(
            all(self.status(ip)["power"] == "standby" for ip in self.fake.demo.devices)
        )
        self.assertFalse(self.fake.mutations("main/setInput"))

    def test_recovery_preflights_preset_and_refuses_changed_identity(self) -> None:
        self.save_preset("preset_1")
        self.inconsistent()
        self.fake.demo.devices[self.a]["inputs"].remove("net_radio")
        with self.assertRaisesRegex(Error, "Bron niet beschikbaar"):
            self.c.dispatch({"action": "activate_preset", "id": "preset_1"})
        self.assertEqual(self.writes(), [])
        self.fake.overrides[self.b, "system/getDeviceInfo"] = {
            "device_id": "replacement"
        }
        with self.assertRaisesRegex(Error, "Apparaat-ID gewijzigd"):
            self.toggle()
        self.assertEqual(self.writes(), [])

    def test_stale_recovery_button_cannot_resume_or_power_off_new_state(self) -> None:
        self.inconsistent()
        observed = self.state()["dashboard_context"]
        self.status(self.b)["power"] = "standby"
        with self.assertRaisesRegex(Error, "Spelerstatus gewijzigd"):
            self.c.dispatch(
                {"action": "dashboard_power", "dashboard_context": observed}
            )
        self.assertEqual(self.writes(), [])

    def test_failed_soundbar_volume_leaves_all_off_available_without_guessing_resume(
        self,
    ) -> None:
        self.power(self.a, "on")
        self.power(self.b, "on")
        self.toggle()  # A previous valid selection must not be resumed after ambiguous shutdown.
        self.toggle()
        self.status(self.z)["input"] = "mc_link"
        self.fake.overrides[self.z, "main/setVolume"] = Error("Yamaha-code 4")
        # Make the target distinct from the current soundbar volume.
        self.status(self.z)["volume"] = 35
        with self.assertRaisesRegex(Error, "Yamaha-code 4"):
            self.power(self.z, "on")
        self.assertEqual(self.status(self.z)["power"], "on")
        self.assertEqual(self.dist(self.z)["group_id"], ZERO)
        self.assertTrue(self.state()["dashboard_power_available"])
        self.fake.calls.clear()
        with self.assertRaisesRegex(Error, "Meerdere actieve bronnen"):
            self.power(self.r, "on")
        self.assertEqual(self.writes(), [])
        self.toggle()
        self.assertEqual(
            {
                ip
                for ip, d in self.fake.demo.devices.items()
                if d["status"]["power"] == "on"
            },
            set(),
        )
        self.assertEqual(self.dist(self.a)["group_id"], ZERO)
        self.assertEqual(self.dist(self.b)["group_id"], ZERO)
        self.assertCountEqual(
            self.fake.mutations("main/setPower"),
            [
                (self.b, {"power": "standby"}, None),
                (self.a, {"power": "standby"}, None),
                (self.z, {"power": "standby"}, None),
            ],
        )
        self.assertNotIn("standby_selection", self.c.cfg)
        self.assertFalse(self.state()["dashboard_power_available"])
        self.assertFalse(self.fake.mutations("main/setVolume"))
        # A fresh exclusive preset restores the one-source rule and allows joining again.
        del self.fake.overrides[self.z, "main/setVolume"]
        self.save_preset("preset_1")
        self.c.dispatch({"action": "activate_preset", "id": "preset_1"})
        self.power(self.r, "on")
        self.assertEqual(self.dist(self.r)["group_id"], self.dist(self.a)["group_id"])
        self.assertEqual(self.status(self.z)["power"], "standby")

    def test_exclusive_preset_reconciles_physically_activated_independent_source(
        self,
    ) -> None:
        self.power(self.a, "on")
        self.power(self.b, "on")
        self.status(self.z).update(power="on", input="tv")
        self.assertIsNone(self.state()["source_menus"])
        self.assertTrue(self.state()["dashboard_power_available"])
        self.save_preset("preset_1")
        self.fake.calls.clear()
        self.c.dispatch({"action": "activate_preset", "id": "preset_1"})
        self.assertEqual(
            self.fake.mutations("main/setPower"), [(self.z, {"power": "standby"}, None)]
        )
        self.assertEqual(self.state()["source_menus"]["ip"], self.a)
        self.power(self.r, "on")
        self.assertEqual(self.dist(self.r)["group_id"], self.dist(self.a)["group_id"])
        self.assertEqual(self.status(self.z)["power"], "standby")

    def test_all_off_multiple_scopes_preflights_every_active_scope(self) -> None:
        self.power(self.a, "on")
        self.power(self.b, "on")
        self.status(self.r)["power"] = "on"
        features = self.fake.demo(self.r, "system/getFeatures")
        features["zone"][0]["func_list"].remove("power")
        self.fake.overrides[self.r, "system/getFeatures"] = features
        self.c.meta[self.r] = self.c.probe(self.r)
        self.fake.calls.clear()
        self.assertFalse(self.state()["dashboard_power_available"])
        with self.assertRaisesRegex(Error, "Stroomregeling niet beschikbaar"):
            self.toggle()
        self.assertEqual(self.writes(), [])
        del self.fake.overrides[self.r, "system/getFeatures"]
        self.c.meta[self.r] = self.c.probe(self.r)
        self.assertTrue(self.state()["dashboard_power_available"])
        self.toggle()
        self.assertTrue(
            all(self.status(ip)["power"] == "standby" for ip in self.fake.demo.devices)
        )

    def test_unconfirmed_shutdown_does_not_store_selection(self) -> None:
        self.power(self.a, "on")
        self.fake.overrides[self.a, "main/setPower"] = {"response_code": 0}
        self.fake.calls.clear()
        with self.assertRaisesRegex(Error, "Opdracht niet bevestigd"):
            self.toggle()
        self.assertNotIn("standby_selection", self.c.cfg)
        self.assertEqual(self.writes(), [(self.a, "main/setPower")])

    def test_unconfirmed_resume_stops_before_group_write(self) -> None:
        self.power(self.a, "on")
        self.power(self.b, "on")
        self.toggle()
        self.fake.overrides[self.b, "main/setPower"] = {"response_code": 0}
        self.fake.calls.clear()
        with self.assertRaisesRegex(Error, "Opdracht niet bevestigd"):
            self.toggle()
        self.assertEqual(self.writes().count((self.b, "main/setPower")), 1)
        self.assertNotIn((self.b, "dist/setClientInfo"), self.writes())
        self.assertEqual(self.status(self.r)["power"], "standby")
