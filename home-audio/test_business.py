"""Regression tests for the real controller logic using a simulated Yamaha API."""

import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from home_audio.demo import Demo
from home_audio.devices import clients
from home_audio.presets import activate_preset
from home_audio.room_names import refresh_room_names
from home_audio.types import ZERO, JsonObject
from server import Controller, Error, make_handler


class RecordedTransport:
    """A stateful fake with explicit responses and a trace of Yamaha commands."""

    def __init__(self) -> None:
        self.demo = Demo()
        self.calls: list[tuple[str, str, JsonObject | None, JsonObject | None]] = []
        self.overrides: dict[tuple[str, str], JsonObject | Error] = {}

    def __call__(
        self,
        ip: str,
        path: str,
        params: JsonObject | None = None,
        body: JsonObject | None = None,
    ) -> JsonObject:
        self.calls.append((ip, path, params, body))
        if (ip, path) in self.overrides:
            value = self.overrides[ip, path]
            if isinstance(value, Error):
                raise value
            return value.copy()
        if path in (
            "netusb/recallRecentItem",
            "netusb/recallPreset",
            "netusb/storePreset",
        ):
            return {"response_code": 0}
        return self.demo(ip, path, params, body)

    def mutations(
        self, path: str
    ) -> list[tuple[str, JsonObject | None, JsonObject | None]]:
        return [(ip, params, body) for ip, p, params, body in self.calls if p == path]


class BusinessTests(unittest.TestCase):
    def setUp(self) -> None:
        self.c = Controller(True)
        self.fake = RecordedTransport()
        self.c.api = self.fake
        self.a, self.b, self.r, self.y, self.z = self.fake.demo.devices
        for ip, name in zip(
            (self.a, self.b, self.r, self.y, self.z),
            (
                "Living room",
                "Dining area",
                "Office receiver",
                "Lounge soundbar",
                "Bedroom soundbar",
            ),
            strict=True,
        ):
            self.c.cfg["devices"][ip]["name"] = name
            self.fake.demo.devices[ip]["room_name"] = name
        sleeper = patch("home_audio.devices.time.sleep", return_value=None)
        sleeper.start()
        self.addCleanup(sleeper.stop)
        self.configure_presets(self.c)

    def configure_presets(self, controller: Controller) -> None:
        controller.state()  # discover device identities, never seed presets by name
        for slot, name, source, rooms in (
            ("preset_1", "Quiet listening", "spotify", [self.z]),
            ("preset_2", "Music session", "spotify", [self.a, self.b, self.y]),
            ("preset_3", "Radio session", "net_radio", [self.a, self.b, self.y]),
        ):
            controller.dispatch(
                {
                    "action": "save_preset",
                    "preset": {
                        "id": slot,
                        "name": name,
                        "icon": "music",
                        "rooms": [
                            {"device_id": ip, "source": source if i == 0 else ""}
                            for i, ip in enumerate(rooms)
                        ],
                    },
                }
            )
        self.fake.calls.clear()

    def name_edits(
        self, controller: Controller, changes: dict[str, object]
    ) -> JsonObject:
        return {
            ip: {
                "identity": controller.cfg["devices"][ip].get("device_id"),
                "original": controller.cfg["devices"][ip]["name"],
                "name": value,
            }
            for ip, value in changes.items()
        }

    def test_new_demo_and_discovery_do_not_seed_personal_presets(self) -> None:
        fresh = Controller(True)
        self.assertEqual(fresh.state()["presets"], [])
        fresh.dispatch({"action": "discover"})
        self.assertEqual(fresh.state()["presets"], [])

    def test_saved_legacy_slot_ids_preserve_all_custom_configuration(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            data = json.loads(json.dumps(self.c.cfg))
            # Deliberately leave the middle slot empty.
            saved = [data["presets"][0], data["presets"][2]]
            saved[0]["id"] = "morning"
            saved[1]["id"] = "daily_net"
            saved[1]["name"] = "My custom preset"
            saved[1]["rooms"][0]["volume"] = 17
            saved[1]["rooms"][1]["volume"] = 32
            saved[1]["rooms"][1]["source"] = "cd"
            saved[1]["mode"] = "separate"
            saved[1]["exclusive"] = False
            data["presets"] = saved
            data["show_vinyl"] = False
            data["speaker_names"] = {self.a: {"a": "Patio"}}
            original = json.dumps(data)
            path.write_text(original)
            live = Controller(False, path)
            live.api = self.fake
            expected = json.loads(original)
            expected["presets"][0]["id"] = "preset_1"
            expected["presets"][1]["id"] = "preset_3"
            expected["presets"][1].pop("mode")
            expected["presets"][1].pop("exclusive")
            expected["presets"][1]["rooms"][1]["source"] = ""
            self.assertEqual(live.cfg, expected)
            self.assertEqual(path.read_text(), original)
            live.dispatch({"action": "activate_preset", "id": "preset_3"})
            self.assertEqual(
                self.fake.demo.devices[self.a]["dist"]["group_name"], "My custom preset"
            )
            live.save()
            self.assertEqual(Controller(False, path).cfg, expected)

    def test_duplicate_slot_ids_are_rejected_without_overwriting_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            data = json.loads(json.dumps(self.c.cfg))
            data["presets"][1]["id"] = "morning"
            original = json.dumps(data)
            path.write_text(original)
            with self.assertRaisesRegex(Error, "dubbele presetposities"):
                Controller(False, path)
            self.assertEqual(path.read_text(), original)

    def group_shortcut(self, kind: str) -> str:
        state = self.c.state()
        plan = state["group_shortcuts"][kind]
        return self.c.dispatch(
            {
                "action": kind,
                "leader": plan["leader"],
                "source": plan["source"],
                "power_context": state["power_context"],
            }
        )

    def test_group_name_follows_manual_membership_and_resets(self) -> None:
        self.c.group(self.a, [self.b, self.b, self.y])
        self.assertEqual(
            self.fake.mutations("dist/setGroupName")[-1],
            (self.a, None, {"name": "Living room +2 ruimtes"}),
        )
        self.c.quick_link(self.a, self.z)
        self.assertEqual(
            self.c.topology()[self.a]["group_name"], "Living room +3 ruimtes"
        )
        self.c.quick_link(self.a, self.b, remove=True)
        self.c.quick_link(self.a, self.y, remove=True)
        self.assertEqual(
            self.c.topology()[self.a]["group_name"], "Living room +1 ruimte"
        )
        self.c.quick_link(self.a, self.z, remove=True)
        self.assertEqual(self.fake.mutations("dist/setGroupName")[-1][2], {"name": ""})
        self.assertEqual(self.c.topology()[self.a]["role"], "none")

    def test_named_preset_switch_and_resync_preserve_current_name(self) -> None:
        activate_preset(self.c, "preset_2")
        self.assertEqual(self.c.topology()[self.a]["group_name"], "Music session")
        gid = self.c.topology()[self.a]["group_id"]
        activate_preset(self.c, "preset_3")
        self.assertEqual(self.c.topology()[self.a]["group_name"], "Radio session")
        self.assertEqual(self.c.topology()[self.a]["group_id"], gid)
        self.group_shortcut("resync")
        self.assertEqual(self.c.topology()[self.a]["group_name"], "Radio session")
        self.c.quick_link(self.a, self.z)
        self.assertEqual(
            self.c.topology()[self.a]["group_name"], "Living room +3 ruimtes"
        )
        self.group_shortcut("resync")
        self.assertEqual(
            self.c.topology()[self.a]["group_name"], "Living room +3 ruimtes"
        )

    def test_custom_preset_name_and_manual_leader_name_are_generic(self) -> None:
        preset = next(p for p in self.c.state()["presets"] if p["id"] == "preset_2")
        preset["name"] = "Evening listening"
        self.c.dispatch({"action": "save_preset", "preset": preset})
        self.c.dispatch({"action": "activate_preset", "id": "preset_2"})
        self.assertEqual(self.c.topology()[self.a]["group_name"], "Evening listening")
        self.c.cfg["devices"][self.r]["name"] = "Office"
        self.c.group(self.r, [self.z])
        self.assertEqual(self.c.topology()[self.r]["group_name"], "Office +1 ruimte")

    def test_whole_house_and_resync_preserve_actual_group_name(self) -> None:
        for ip in (self.b, self.r, self.y, self.z):
            self.fake.demo.devices[ip]["status"]["power"] = "standby"
        self.group_shortcut("whole")
        self.assertEqual(self.c.topology()[self.a]["group_name"], "Hele huis")
        self.group_shortcut("resync")
        self.assertEqual(self.c.topology()[self.a]["group_name"], "Hele huis")
        self.fake.demo.devices[self.a]["dist"]["group_name"] = "Custom group"
        self.group_shortcut("resync")
        self.assertEqual(self.c.topology()[self.a]["group_name"], "Custom group")

    def test_naming_error_does_not_prevent_group_or_preset(self) -> None:
        self.fake.overrides[self.a, "dist/setGroupName"] = Error("unsupported")
        with self.assertLogs("home_audio.groups", level="WARNING"):
            activate_preset(self.c, "preset_3")
        self.assertEqual(set(clients(self.c.topology()[self.a])), {self.b, self.y})
        self.assertEqual(self.c.ready(self.a)["status"]["input"], "net_radio")
        self.assertEqual(self.c.ready(self.z)["status"]["power"], "standby")
        with self.assertLogs("home_audio.groups", level="WARNING"):
            self.c.quick_link(self.a, self.z)
        self.assertEqual(
            set(clients(self.c.topology()[self.a])), {self.b, self.y, self.z}
        )

    def test_group_name_utf8_limit_preserves_count(self) -> None:
        self.c.cfg["devices"][self.a]["name"] = "🎵" * 40
        self.c.group(self.a, [self.b])
        name = self.c.topology()[self.a]["group_name"]
        self.assertLessEqual(len(name.encode("utf-8")), 128)
        self.assertTrue(name.endswith(" +1 ruimte"))
        self.assertTrue(name.startswith("🎵"))

    def test_failed_group_is_never_named(self) -> None:
        self.fake.overrides[self.a, "dist/startDistribution"] = Error("failure")
        with self.assertRaises(Error):
            self.c.group(self.a, [self.b])
        self.assertEqual(self.fake.mutations("dist/setGroupName"), [])
        self.assertEqual(self.c.topology()[self.a]["role"], "none")

    def test_device_renaming_and_validation(self) -> None:
        self.c.dispatch(
            {
                "action": "settings",
                "main": self.a,
                "satellite": self.r,
                "name_edits": self.name_edits(self.c, {self.b: "  Dining room  "}),
            }
        )
        self.assertEqual(self.c.cfg["devices"][self.b]["name"], "Dining room")
        self.assertEqual(self.c.cfg["satellite"], self.r)
        with self.assertRaisesRegex(Error, "verschillen"):
            self.c.dispatch({"action": "settings", "main": self.a, "satellite": self.a})
        with self.assertRaisesRegex(Error, "bekend"):
            self.c.dispatch({"action": "settings", "main": "192.168.9.9"})
        self.c.dispatch({"action": "forget", "ip": self.r})
        self.assertEqual(self.c.cfg["satellite"], "")
        self.assertNotIn(self.r, self.c.cfg["devices"])
        self.assertIn(
            self.r, self.fake.demo.devices
        )  # forget never resets the physical device

    def test_config_persistence_and_device_ip_migration(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            live = Controller(False, path)
            live.api = self.fake
            live.add(self.b)
            live.add(self.a)
            live.add(self.y)
            live.dispatch(
                {
                    "action": "settings",
                    "main": self.a,
                    "name_edits": self.name_edits(live, {self.a: "My record player"}),
                }
            )
            new = "192.168.99.17"
            self.fake.demo.devices[new] = self.fake.demo.devices.pop(self.a)
            self.fake.overrides[new, "system/getDeviceInfo"] = {
                "model_name": "R-N602",
                "device_id": self.a,
            }
            live.add(new)
            recovered = Controller(False, path)
            self.assertEqual(recovered.cfg["main"], new)
            self.assertEqual(recovered.cfg["devices"][new]["name"], "My record player")
            self.assertNotIn(self.a, recovered.cfg["devices"])
            self.assertEqual(list(recovered.cfg["devices"]), [self.b, new, self.y])
            self.assertFalse(path.with_suffix(".tmp").exists())

    def test_discovery_skips_invalid_devices(self) -> None:
        self.c.demo = False
        with tempfile.TemporaryDirectory() as tmp:
            self.c.config = Path(tmp) / "config.json"
            invalid = "192.168.99.10"
            self.fake.overrides[invalid, "system/getDeviceInfo"] = Error("offline")
            with patch(
                "home_audio.controller.discover", return_value=[self.a, invalid]
            ):
                result = self.c.dispatch({"action": "discover"})
            self.assertIn("1 Yamaha", result)
            self.assertNotIn(invalid, self.c.cfg["devices"])

    def test_status_normalises_zero_group_and_reports_offline(self) -> None:
        self.fake.demo.devices[self.a]["dist"].update(role="client", group_id=ZERO)
        self.assertEqual(self.c.ready(self.a)["dist"]["role"], "none")
        self.fake.overrides[self.a, "dist/getDistributionInfo"] = Error("no link")
        self.assertEqual(self.c.status(self.a)["link_error"], "no link")
        with self.assertRaisesRegex(Error, "Link-status"):
            self.c.topology()
        self.fake.overrides[self.a, "main/getStatus"] = Error("offline")
        self.assertFalse(self.c.status(self.a)["online"])
        with self.assertRaisesRegex(Error, "bereikbaar"):
            self.c.ready(self.a)

    def test_volume_respects_step_and_current_max(self) -> None:
        self.c.ready(self.a)
        self.c.meta[self.a]["volume_range"] = {"min": 0, "max": 80, "step": 3}
        self.fake.demo.devices[self.a]["status"]["max_volume"] = 20
        self.c.setting(self.a, "volume", 100)
        self.assertEqual(self.c.ready(self.a)["status"]["volume"], 18)
        self.c.setting(self.a, "volume", -100)
        self.assertEqual(self.c.ready(self.a)["status"]["volume"], 0)
        with self.assertRaisesRegex(Error, "Volumebereik"):
            self.c.setting(self.a, "volume", "invalid")

    def test_source_powers_on_and_mute_and_invalid_commands(self) -> None:
        self.c.setting(self.z, "source", "spotify")
        self.assertEqual(self.c.ready(self.z)["status"]["power"], "on")
        self.assertEqual(self.c.ready(self.z)["status"]["input"], "spotify")
        self.c.setting(self.z, "mute", True)
        self.assertTrue(self.c.ready(self.z)["status"]["mute"])
        for kind, value in (
            ("power", "invalid"),
            ("mute", "invalid"),
            ("mode", "invalid"),
            ("source", "mc_link"),
            ("unknown", 1),
        ):
            with self.subTest(kind=kind), self.assertRaises(Error):
                self.c.setting(self.z, kind, value)
        self.c.dispatch({"action": "alloff"})
        self.assertTrue(
            all(d["status"]["power"] == "standby" for d in self.c.state()["devices"])
        )

    def test_alloff_reports_failure_but_continues(self) -> None:
        self.fake.overrides[self.a, "main/setPower"] = Error("offline")
        with self.assertRaisesRegex(Error, "Niet alle"):
            self.c.dispatch({"action": "alloff"})
        self.assertEqual(self.c.ready(self.b)["status"]["power"], "standby")

    def test_vinyl_line_cd_without_network_group(self) -> None:
        self.fake.demo.devices[self.b]["inputs"].append("line_cd")
        self.c.meta.pop(self.b, None)
        self.c.group(self.a, [self.b, self.y])
        self.c.vinyl()
        self.assertEqual(self.c.ready(self.a)["status"]["input"], "phono")
        self.assertEqual(self.c.ready(self.b)["status"]["input"], "line_cd")
        self.assertEqual(self.c.ready(self.y)["dist"]["role"], "none")
        self.assertEqual(self.c.ready(self.a)["dist"]["role"], "none")
        self.assertEqual(self.c.ready(self.a)["status"]["volume"], 25)

    def test_vinyl_is_exclusive_after_linked_preset_and_stops_other_group(self) -> None:
        for slot in ("preset_2", "preset_3"):
            with self.subTest(slot=slot):
                self.c.dispatch({"action": "activate_preset", "id": slot})
                self.c.group(self.r, [self.z])  # unrelated active group
                self.c.dispatch({"action": "vinyl"})
                state = self.c.state()["devices"]
                self.assertEqual(
                    {d["ip"] for d in state if d["status"]["power"] == "on"},
                    {self.a, self.b},
                )
                self.assertTrue(all(d["dist"]["role"] == "none" for d in state))
                self.assertEqual(self.c.ready(self.a)["status"]["input"], "phono")
                self.assertEqual(self.c.ready(self.b)["status"]["input"], "cd")

    def test_vinyl_reports_standby_failure_but_attempts_remaining_rooms(self) -> None:
        self.c.dispatch({"action": "activate_preset", "id": "preset_2"})
        self.c.setting(self.r, "power", "on")
        self.c.setting(self.z, "power", "on")
        self.fake.overrides[self.r, "main/setPower"] = Error("standby failed")
        with self.assertRaisesRegex(Error, "overige ruimtes in standby"):
            self.c.dispatch({"action": "vinyl"})
        self.assertEqual(self.c.ready(self.r)["status"]["power"], "on")
        self.assertEqual(self.c.ready(self.y)["status"]["power"], "standby")
        self.assertEqual(self.c.ready(self.z)["status"]["power"], "standby")
        self.assertEqual(self.c.ready(self.a)["status"]["input"], "spotify")

    def test_vinyl_validates_sources_before_stopping_other_rooms(self) -> None:
        self.c.dispatch({"action": "activate_preset", "id": "preset_2"})
        self.fake.demo.devices[self.a]["inputs"].remove("phono")
        self.fake.calls.clear()
        with self.assertRaisesRegex(Error, "PHONO ontbreekt"):
            self.c.dispatch({"action": "vinyl"})
        self.assertFalse(any("/set" in path for _, path, _, _ in self.fake.calls))
        self.assertEqual(self.c.ready(self.y)["status"]["power"], "on")

    def test_single_room_preset_only_selected_soundbar(self) -> None:
        self.c.group(self.a, [self.b, self.y])
        self.c.dispatch({"action": "activate_preset", "id": "preset_1"})
        active = [d for d in self.c.state()["devices"] if d["status"]["power"] == "on"]
        self.assertEqual([d["ip"] for d in active], [self.z])
        self.assertEqual(active[0]["status"]["input"], "spotify")
        self.assertEqual(active[0]["dist"]["role"], "none")

    def test_linked_presets_retain_existing_group_and_stop_independent_room(
        self,
    ) -> None:
        self.c.setting(self.r, "power", "on")
        self.c.dispatch({"action": "activate_preset", "id": "preset_2"})
        top = self.c.topology()
        self.assertEqual(set(clients(top[self.a])), {self.b, self.y})
        self.assertEqual(self.c.ready(self.a)["status"]["input"], "spotify")
        gid = top[self.a]["group_id"]
        self.fake.calls.clear()
        self.c.dispatch({"action": "activate_preset", "id": "preset_3"})
        self.assertEqual(self.c.ready(self.a)["status"]["input"], "net_radio")
        self.assertEqual(self.c.topology()[self.a]["group_id"], gid)
        self.assertEqual(self.fake.mutations("dist/setServerInfo"), [])
        self.assertEqual(self.c.ready(self.r)["status"]["power"], "standby")
        self.assertEqual(self.c.ready(self.z)["status"]["power"], "standby")
        self.assertEqual(self.fake.mutations("main/setPower"), [])

    def test_switching_exclusive_presets_stops_previous_rooms(self) -> None:
        scenarios = [
            ("preset_1", {self.z}),
            ("preset_3", {self.a, self.b, self.y}),
            ("preset_2", {self.a, self.b, self.y}),
            ("preset_1", {self.z}),
        ]
        for preset, selected in scenarios:
            with self.subTest(preset=preset):
                activate_preset(self.c, preset)
                active = {
                    d["ip"]
                    for d in self.c.state()["devices"]
                    if d["status"]["power"] == "on"
                }
                self.assertEqual(active, selected)
                for ip in set(self.c.cfg["devices"]) - selected:
                    self.assertEqual(self.c.ready(ip)["dist"]["role"], "none")

    def test_preset_stops_unrelated_group_without_rebuilding_selected_group(
        self,
    ) -> None:
        activate_preset(self.c, "preset_2")
        existing = self.c.topology()[self.a]["group_id"]
        # Simulate the user manually starting a second group.
        self.c.group(self.r, [self.z])
        self.fake.calls.clear()
        activate_preset(self.c, "preset_3")
        self.assertEqual(self.c.topology()[self.a]["group_id"], existing)
        for ip in (self.r, self.z):
            self.assertEqual(self.c.ready(ip)["status"]["power"], "standby")
            self.assertEqual(self.c.ready(ip)["dist"]["role"], "none")
        self.assertEqual(
            self.fake.mutations("dist/setServerInfo"),
            [(self.r, None, {"group_id": ""})],
        )

    def test_listening_preset_reports_failure_but_stops_other_unused_room(self) -> None:
        self.c.setting(self.r, "power", "on")
        self.c.setting(self.z, "power", "on")
        self.fake.overrides[self.r, "main/setPower"] = Error("standby failed")
        with self.assertRaisesRegex(Error, "overige ruimtes in standby"):
            activate_preset(self.c, "preset_3")
        self.assertEqual(self.c.ready(self.r)["status"]["power"], "on")
        self.assertEqual(self.c.ready(self.z)["status"]["power"], "standby")

    def test_tv_preset_icon_is_saved_and_assets_are_allowlisted(self) -> None:
        self.c.dispatch(
            {
                "action": "save_preset",
                "preset": {
                    "id": "preset_4",
                    "name": "TV",
                    "icon": "tv",
                    "rooms": [{"device_id": self.a, "source": "net_radio"}],
                },
            }
        )
        tv = next(p for p in self.c.state()["presets"] if p["id"] == "preset_4")
        self.assertEqual(tv["icon"], "tv")

    def test_all_six_slots_and_main_only_vinyl(self) -> None:
        for i in (6, 4, 5):
            self.c.dispatch(
                {
                    "action": "save_preset",
                    "preset": {
                        "id": f"preset_{i}",
                        "name": f"Slot {i}",
                        "icon": "sun",
                        "rooms": [{"device_id": self.z, "source": "spotify"}],
                    },
                }
            )
        self.assertEqual(
            [p["id"] for p in self.c.state()["presets"]],
            [f"preset_{i}" for i in range(1, 7)],
        )
        activate_preset(self.c, "preset_6")
        self.c.dispatch({"action": "delete_preset", "id": "preset_6"})
        self.c.cfg["satellite"] = ""
        self.assertTrue(self.c.state()["show_vinyl"])
        self.c.vinyl()
        self.assertEqual(
            {
                d["ip"]
                for d in self.c.state()["devices"]
                if d["status"]["power"] == "on"
            },
            {self.a},
        )
        self.assertEqual(self.c.ready(self.a)["status"]["input"], "phono")
        self.assertEqual(self.c.ready(self.a)["status"]["volume"], 25)

    def test_standby_writes_precede_selected_playback(self) -> None:
        self.fake.calls.clear()
        activate_preset(self.c, "preset_1")
        writes = [
            (ip, path, params)
            for ip, path, params, _ in self.fake.calls
            if path in ("main/setPower", "main/setInput")
        ]
        last_standby = max(
            i
            for i, (_, _, params) in enumerate(writes)
            if params == {"power": "standby"}
        )
        first_selected = next(i for i, (ip, _, _) in enumerate(writes) if ip == self.z)
        self.assertLess(last_standby, first_selected)

    def test_unconfirmed_standby_blocks_preset_without_repeated_write(self) -> None:
        self.fake.overrides[self.a, "main/setPower"] = {"response_code": 0}
        self.fake.calls.clear()
        with self.assertRaisesRegex(Error, "Opdracht niet bevestigd"):
            activate_preset(self.c, "preset_1")
        self.assertEqual(self.fake.mutations("main/setInput"), [])
        self.assertEqual(
            [
                params
                for ip, params, _ in self.fake.mutations("main/setPower")
                if ip == self.a
            ],
            [{"power": "standby"}],
        )
        self.assertEqual(self.c.ready(self.z)["status"]["power"], "standby")

    def test_changed_unused_receiver_identity_blocks_exclusive_preset(self) -> None:
        self.fake.overrides[self.r, "system/getDeviceInfo"] = {"device_id": "different"}
        self.fake.calls.clear()
        with self.assertRaisesRegex(Error, "Apparaat-ID gewijzigd"):
            activate_preset(self.c, "preset_1")
        self.assertFalse(any("/set" in path for _, path, _, _ in self.fake.calls))

    def test_preset_rejects_missing_or_ambiguous_identity_before_commands(self) -> None:
        record = self.c.cfg["devices"].pop(self.z)
        with self.assertRaisesRegex(Error, "Ruimte niet uniek"):
            activate_preset(self.c, "preset_1")
        self.c.cfg["devices"][self.z] = record
        self.c.cfg["devices"][self.b]["device_id"] = self.z
        with self.assertRaisesRegex(Error, "Ruimte niet uniek"):
            activate_preset(self.c, "preset_1")
        with self.assertRaisesRegex(Error, "Onbekende preset"):
            activate_preset(self.c, "invalid")
        self.assertEqual(self.fake.mutations("main/setPower"), [])

    def test_preset_bindings_survive_verified_rename_and_rediscovery(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            live = Controller(False, path)
            live.api = self.fake
            for ip, record in self.c.cfg["devices"].items():
                live.add(ip)
                live.cfg["devices"][ip]["name"] = record["name"]
            self.configure_presets(live)
            live.dispatch(
                {
                    "action": "settings",
                    "main": self.a,
                    "satellite": self.b,
                    "name_edits": self.name_edits(
                        live,
                        {
                            self.a: "Vinyl corner",
                            self.b: "Dining",
                            self.y: "Grey",
                            self.z: "Black",
                        },
                    ),
                }
            )
            bindings = live.cfg.get("presets", []).copy()
            self.assertEqual(len(self.fake.mutations("system/setNameText")), 4)
            recovered = Controller(False, path)
            recovered.api = self.fake
            self.assertEqual(recovered.cfg.get("presets", []), bindings)
            new = "192.168.99.17"
            self.fake.demo.devices[new] = self.fake.demo.devices.pop(self.y)
            self.fake.overrides[new, "system/getDeviceInfo"] = {
                "model_name": "YAS-306",
                "device_id": self.y,
            }
            recovered.add(new)
            activate_preset(recovered, "preset_2")
            self.assertEqual(set(clients(recovered.topology()[self.a])), {self.b, new})
            activate_preset(recovered, "preset_1")
            self.assertEqual(recovered.ready(self.z)["status"]["input"], "spotify")

    def test_yamaha_rename_is_explicit_and_verified(self) -> None:
        self.fake.demo.devices[self.r]["room_name"] = "Changed physically"
        self.fake.overrides[self.z, "system/getDeviceInfo"] = Error("offline")
        self.c.dispatch(
            {
                "action": "settings",
                "name_edits": self.name_edits(
                    self.c, {self.b: "Dining room", self.a: "Living room"}
                ),
            }
        )
        self.assertEqual(
            self.fake.mutations("system/setNameText"),
            [(self.b, None, {"id": "main", "text": "Dining room"})],
        )
        self.assertEqual(self.c.cfg["devices"][self.b]["name"], "Dining room")
        self.assertEqual(
            self.fake.demo.devices[self.r]["room_name"], "Changed physically"
        )
        self.assertFalse(any(ip == self.z for ip, _, _, _ in self.fake.calls))
        self.fake.calls.clear()
        self.c.dispatch({"action": "settings", "name_edits": {}})
        self.assertEqual(self.fake.calls, [])

    def test_name_sync_across_independent_installations(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            other = Controller(False, Path(tmp) / "other.json")
            other.api = self.fake
            other.add(self.a)
            self.c.dispatch(
                {
                    "action": "settings",
                    "name_edits": self.name_edits(self.c, {self.a: "New room"}),
                }
            )
            self.assertEqual(other.state()["devices"][0]["name"], "Living room")
            refresh_room_names(other)
            self.assertEqual(other.state()["devices"][0]["name"], "New room")
            self.assertEqual(
                Controller(False, other.config).cfg["devices"][self.a]["name"],
                "New room",
            )
            fresh = Controller(False, Path(tmp) / "fresh.json")

            def stale_aggregate(
                ip: str,
                path: str,
                params: JsonObject | None = None,
                body: JsonObject | None = None,
            ) -> JsonObject:
                if path == "system/getNameText" and not params:
                    return {"zone_list": [{"id": "main", "text": "Old aggregate name"}]}
                return self.fake(ip, path, params, body)

            fresh.api = stale_aggregate
            fresh.add(self.a)
            self.assertEqual(fresh.state()["devices"][0]["name"], "New room")
            self.assertEqual(
                self.fake.mutations("system/setNameText"),
                [(self.a, None, {"id": "main", "text": "New room"})],
            )

    def test_refresh_reads_each_name_and_preserves_offline_and_identity_mismatch(
        self,
    ) -> None:
        self.fake.demo.devices[self.a]["room_name"] = "New"
        self.fake.demo.devices[self.z]["room_name"] = "Unavailable"
        self.fake.overrides[self.z, "system/getNameText"] = Error("offline")
        self.fake.overrides[self.r, "system/getDeviceInfo"] = {"device_id": "wrong"}
        self.fake.demo.devices[self.r]["room_name"] = "Another device"
        refresh_room_names(self.c)
        self.assertEqual(self.c.cfg["devices"][self.a]["name"], "New")
        self.assertEqual(self.c.cfg["devices"][self.z]["name"], "Bedroom soundbar")
        self.assertEqual(self.c.cfg["devices"][self.r]["name"], "Office receiver")
        self.assertFalse(any("set" in path for _, path, _, _ in self.fake.calls))
        self.assertEqual(
            self.c.cfg.get("presets", [])[0]["rooms"][0]["device_id"], self.z
        )

    def test_settings_observed_context_rejects_stale_structural_form(self) -> None:
        observed = self.c.state()["settings_context"]
        self.status_context_change()
        self.assertEqual(self.c.state()["settings_context"], observed)
        self.c.dispatch({"action": "settings", "show_vinyl": False})
        with self.assertRaisesRegex(Error, "Instellingen gewijzigd"):
            self.c.dispatch(
                {
                    "action": "settings",
                    "settings_context": observed,
                    "name_edits": self.name_edits(self.c, {self.a: "New"}),
                }
            )
        self.assertEqual(self.fake.mutations("system/setNameText"), [])

    def status_context_change(self) -> None:
        self.fake.demo.devices[self.r]["status"].update(volume=32, power="standby")

    def test_stale_name_preflight_does_not_overwrite_external_or_other_browser(
        self,
    ) -> None:
        edits = self.name_edits(self.c, {self.a: "New", self.b: "New dining"})
        self.fake.demo.devices[self.b]["room_name"] = "External"
        with self.assertRaisesRegex(Error, "naam gewijzigd"):
            self.c.dispatch({"action": "settings", "name_edits": edits})
        self.assertEqual(self.fake.mutations("system/setNameText"), [])
        refresh_room_names(self.c)
        with self.assertRaisesRegex(Error, "naam gewijzigd"):
            self.c.dispatch({"action": "settings", "name_edits": edits})
        self.assertEqual(self.fake.mutations("system/setNameText"), [])

    def test_rename_checks_utf8_length_and_all_edited_devices_before_writing(
        self,
    ) -> None:
        for value in ("", "é" * 33, 12, "invalid\x00name"):
            with self.subTest(value=value), self.assertRaises(Error):
                self.c.dispatch(
                    {
                        "action": "settings",
                        "name_edits": self.name_edits(
                            self.c, {self.a: "New", self.b: value}
                        ),
                    }
                )
        self.fake.overrides[self.b, "system/getDeviceInfo"] = Error("offline")
        with self.assertRaisesRegex(Error, "offline"):
            self.c.dispatch(
                {
                    "action": "settings",
                    "name_edits": self.name_edits(
                        self.c, {self.a: "New", self.b: "New too"}
                    ),
                }
            )
        self.assertEqual(self.fake.mutations("system/setNameText"), [])
        self.assertEqual(self.c.cfg["devices"][self.a]["name"], "Living room")

    def test_unconfirmed_rename_does_not_change_cached_name(self) -> None:
        self.fake.overrides[self.b, "system/setNameText"] = {"response_code": 0}
        with self.assertRaisesRegex(Error, "niet bevestigd"):
            self.c.dispatch(
                {
                    "action": "settings",
                    "name_edits": self.name_edits(self.c, {self.b: "New"}),
                }
            )
        self.assertEqual(self.c.cfg["devices"][self.b]["name"], "Dining area")

    def test_partial_rename_retains_confirmed_names_and_retries_only_explicitly(
        self,
    ) -> None:
        self.fake.overrides[self.b, "system/setNameText"] = Error("rename failed")
        edits = self.name_edits(
            self.c, {self.a: "New LP", self.b: "New Dining", self.z: "New Bedroom"}
        )
        with self.assertRaisesRegex(Error, "Bevestigd: New LP"):
            self.c.dispatch({"action": "settings", "name_edits": edits})
        self.assertEqual(self.c.cfg["devices"][self.a]["name"], "New LP")
        self.assertEqual(self.c.cfg["devices"][self.b]["name"], "Dining area")
        self.assertEqual(self.c.cfg["devices"][self.z]["name"], "Bedroom soundbar")
        self.assertEqual(len(self.fake.mutations("system/setNameText")), 2)
        del self.fake.overrides[self.b, "system/setNameText"]
        self.c.dispatch({"action": "settings", "name_edits": edits})
        self.assertEqual(self.c.cfg["devices"][self.b]["name"], "New Dining")
        self.assertEqual(self.c.cfg["devices"][self.z]["name"], "New Bedroom")
        self.assertEqual(
            [ip for ip, _, _ in self.fake.mutations("system/setNameText")],
            [self.a, self.b, self.b, self.z],
        )

    def test_old_settings_request_rejected_without_writing_names(self) -> None:
        with self.assertRaisesRegex(Error, "Instellingen gewijzigd"):
            self.c.dispatch({"action": "settings", "names": {self.a: "Old client"}})
        self.assertEqual(self.fake.mutations("system/setNameText"), [])

    def test_preset_never_rebinds_by_name_after_forget(self) -> None:
        self.c.state()
        self.fake.calls.clear()
        self.c.dispatch({"action": "forget", "ip": self.z})
        self.assertEqual(self.fake.calls, [])
        self.c.cfg["devices"][self.y]["name"] = "Bedroom soundbar"
        self.assertEqual(self.c.cfg.get("presets", [])[0]["rooms"], [])
        with self.assertRaisesRegex(Error, "Configureer deze preset opnieuw"):
            activate_preset(self.c, "preset_1")
        self.assertEqual(self.fake.calls, [])

    def test_forget_follower_and_leader_update_presets_and_invalidate_resume(
        self,
    ) -> None:
        self.c.cfg["speaker_names"] = {self.b: {"a": "Patio"}}
        self.c.cfg["standby_selection"] = {
            "kind": "manual",
            "rooms": [{"device_id": self.b}],
        }
        self.c.last_activated_preset = self.c.cfg.get("presets", [])[1]
        self.c.cfg["satellite"] = self.b
        self.fake.calls.clear()
        self.c.dispatch({"action": "forget", "ip": self.b, "device_id": self.b})
        self.assertEqual(self.c.cfg["satellite"], "")
        self.assertNotIn(self.b, self.c.cfg.get("speaker_names", {}))
        self.assertNotIn("standby_selection", self.c.cfg)
        self.assertIsNone(self.c.last_activated_preset)
        p = self.c.cfg.get("presets", [])[1]
        self.assertEqual([r["device_id"] for r in p["rooms"]], [self.a, self.y])
        self.assertEqual(p["rooms"][0]["source"], "spotify")
        p["rooms"][1]["volume"] = 33
        self.c.dispatch({"action": "forget", "ip": self.a, "device_id": self.a})
        self.assertEqual(self.c.cfg["main"], "")
        self.assertEqual(
            p["rooms"], [{"device_id": self.y, "source": "", "volume": 33}]
        )
        self.assertEqual(self.fake.calls, [])
        with self.assertRaisesRegex(Error, "Configureer deze preset opnieuw"):
            activate_preset(self.c, p["id"])
        self.assertEqual(self.fake.calls, [])

    def test_forgotten_identity_stays_excluded_after_ip_change_and_restart(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "config.json"
            self.c.demo = False
            self.c.config = path
            self.c.dispatch({"action": "forget", "ip": self.z, "device_id": self.z})
            moved = "192.168.99.17"
            self.fake.demo.devices[moved] = self.fake.demo.devices.pop(self.z)
            self.fake.overrides[moved, "system/getDeviceInfo"] = {
                "model_name": "YAS-306",
                "device_id": self.z,
            }
            live = Controller(False, path)
            live.api = self.fake
            with patch("home_audio.controller.discover", return_value=[self.a, moved]):
                self.assertIn("1 Yamaha", live.dispatch({"action": "discover"}))
            self.assertNotIn(moved, live.cfg["devices"])
            self.assertIn(self.z, live.cfg.get("forgotten_device_ids", []))
            live.dispatch({"action": "add", "ip": moved})
            self.assertEqual(live.cfg["devices"][moved].get("device_id"), self.z)
            self.assertNotIn(self.z, live.cfg.get("forgotten_device_ids", []))
            self.assertEqual(live.cfg.get("presets", [])[0]["rooms"], [])

    def test_forget_address_fallback_and_stale_identity_are_local(self) -> None:
        self.fake.calls.clear()
        with self.assertRaisesRegex(Error, "Apparaat-ID gewijzigd"):
            self.c.dispatch({"action": "forget", "ip": self.r, "device_id": "wrong"})
        self.c.cfg["devices"][self.r].pop("device_id", None)
        self.c.dispatch({"action": "forget", "ip": self.r})
        self.assertEqual(self.fake.calls, [])
        self.assertIsNone(self.c.add(self.r, from_discovery=True))
        self.assertNotIn(self.r, self.c.cfg["devices"])
        self.assertEqual(self.c.add(self.r), self.r)
        self.assertNotIn(self.r, self.c.cfg.get("forgotten_addresses", []))

    def test_forget_failed_save_does_not_change_config(self) -> None:
        before = json.dumps(self.c.cfg, sort_keys=True)
        self.fake.calls.clear()
        with patch.object(self.c, "save", side_effect=OSError("test failure")):
            with self.assertRaisesRegex(Error, "Apparaat kon niet worden vergeten"):
                self.c.dispatch({"action": "forget", "ip": self.a})
        self.assertEqual(json.dumps(self.c.cfg, sort_keys=True), before)
        self.assertEqual(self.fake.calls, [])

    def test_rename_and_preset_refuse_changed_identity(self) -> None:
        self.c.state()
        self.fake.overrides[self.z, "system/getDeviceInfo"] = {
            "device_id": "unexpected",
            "model_name": "YAS-306",
        }
        with self.assertRaisesRegex(Error, "apparaat-ID gewijzigd"):
            self.c.dispatch(
                {
                    "action": "settings",
                    "name_edits": self.name_edits(self.c, {self.z: "New Name"}),
                }
            )
        with self.assertRaisesRegex(Error, "Apparaat-ID gewijzigd"):
            activate_preset(self.c, "preset_1")
        self.assertEqual(self.fake.mutations("system/setNameText"), [])
        self.assertEqual(self.fake.mutations("main/setPower"), [])

    def test_offline_device_keeps_cached_name_and_preset_binding(self) -> None:
        self.fake.overrides[self.z, "system/getDeviceInfo"] = Error("offline")
        with self.assertRaisesRegex(Error, "offline"):
            self.c.dispatch(
                {
                    "action": "settings",
                    "name_edits": self.name_edits(self.c, {self.z: "New name"}),
                }
            )
        self.assertEqual(self.c.cfg["devices"][self.z]["name"], "Bedroom soundbar")
        self.assertEqual(
            self.c.cfg.get("presets", [])[0]["rooms"][0]["device_id"], self.z
        )
        self.assertEqual(self.fake.mutations("system/setNameText"), [])

    def test_configurable_presets_persist(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            live = Controller(False, path)
            live.api = self.fake
            for ip, record in self.c.cfg["devices"].items():
                live.add(ip)
                live.cfg["devices"][ip]["name"] = record["name"]
            self.assertEqual(live.state()["presets"], [])
            self.configure_presets(live)
            presets = live.state()["presets"]
            self.assertEqual(
                [p["name"] for p in presets],
                ["Quiet listening", "Music session", "Radio session"],
            )
            p = presets[0]
            p["name"] = "Read a book"
            p["rooms"] = [{"device_id": self.r, "source": "cd"}]
            self.fake.calls.clear()
            live.dispatch({"action": "save_preset", "preset": p})
            self.assertFalse(any("/set" in path for _, path, _, _ in self.fake.calls))
            live.dispatch({"action": "delete_preset", "id": "preset_3"})
            recovered = Controller(False, path)
            recovered.api = self.fake
            self.assertEqual(
                [p["name"] for p in recovered.state()["presets"]],
                ["Read a book", "Music session"],
            )
            recovered.setting(self.z, "source", "spotify")
            recovered.dispatch({"action": "activate_preset", "id": "preset_1"})
            self.assertEqual(recovered.ready(self.r)["status"]["input"], "cd")
            self.assertEqual(recovered.ready(self.z)["status"]["power"], "standby")

    def test_legacy_separate_sources_migrate_to_one_source_and_optional_volume(
        self,
    ) -> None:
        self.c.state()
        self.fake.demo.devices[self.b]["inputs"].append("line_cd")
        self.c.meta.pop(self.b)
        self.c.ready(self.b)
        p = {
            "id": "preset_1",
            "name": "Two sources",
            "icon": "record",
            "mode": "separate",
            "exclusive": True,
            "rooms": [
                {"device_id": self.a, "source": "spotify", "volume": 10},
                {"device_id": self.b, "source": "cd"},
            ],
        }
        self.c.dispatch({"action": "save_preset", "preset": p})
        self.c.dispatch({"action": "activate_preset", "id": "preset_1"})
        self.assertEqual(self.c.ready(self.a)["status"]["input"], "spotify")
        self.assertEqual(self.c.ready(self.b)["status"]["input"], "mc_link")
        self.assertEqual(self.c.ready(self.a)["status"]["volume"], 10)
        self.assertEqual(self.c.ready(self.b)["status"]["volume"], 25)
        self.assertEqual(self.c.ready(self.z)["status"]["power"], "standby")
        self.assertEqual(self.c.ready(self.a)["dist"]["role"], "server")
        self.assertEqual(self.c.cfg.get("presets", [])[0]["rooms"][1]["source"], "")

    def test_invalid_editor_inputs_do_not_change_presets_or_hardware(self) -> None:
        self.c.state()
        original = json.dumps(self.c.cfg.get("presets", []))
        valid = {
            "id": "preset_1",
            "name": "Test",
            "icon": "sun",
            "mode": "separate",
            "exclusive": True,
            "rooms": [{"device_id": self.z, "source": "spotify"}],
        }
        for invalid in (
            None,
            {**valid, "id": "fourth"},
            {**valid, "name": ""},
            {**valid, "icon": "unknown"},
            {**valid, "name": "Bad\x00name"},
            {**valid, "rooms": None},
            {**valid, "rooms": []},
            {**valid, "rooms": [None]},
            {**valid, "rooms": valid["rooms"] * 2},
            {**valid, "rooms": [{"device_id": "missing", "source": "spotify"}]},
            {**valid, "rooms": [{"device_id": self.z, "source": "mc_link"}]},
            {**valid, "rooms": [{"device_id": self.z, "source": "airplay"}]},
            {**valid, "rooms": [{"device_id": self.z, "source": "napster"}]},
            {
                **valid,
                "rooms": [{"device_id": self.z, "source": "spotify", "volume": 101}],
            },
        ):
            with self.subTest(invalid=invalid), self.assertRaises(Error):
                self.c.dispatch({"action": "save_preset", "preset": invalid})
        self.assertEqual(json.dumps(self.c.cfg.get("presets", [])), original)
        self.assertFalse(any("/set" in path for _, path, _, _ in self.fake.calls))
        with self.assertRaises(Error):
            self.c.dispatch({"action": "delete_preset", "id": "fourth"})

    def test_hide_vinyl_keeps_assignments(self) -> None:
        self.assertTrue(self.c.state()["show_vinyl"])
        self.c.dispatch(
            {
                "action": "settings",
                "main": self.a,
                "satellite": self.b,
                "show_vinyl": False,
            }
        )
        self.assertFalse(self.c.state()["show_vinyl"])
        self.assertEqual(self.c.cfg["main"], self.a)
        self.assertEqual(self.c.cfg["satellite"], self.b)
        with self.assertRaises(Error):
            self.c.dispatch({"action": "settings", "show_vinyl": "false"})

    def test_speaker_outputs_are_independent_and_follow_hardware_state(self) -> None:
        ds = {d["ip"]: d for d in self.c.state()["devices"]}
        self.assertEqual(ds[self.a]["speakers"], {"a": True, "b": False})
        self.assertEqual(ds[self.y]["speakers"], {})
        self.fake.calls.clear()
        command = {"action": "speaker", "ip": self.a, "device_id": self.a}
        self.c.dispatch({**command, "channel": "b", "enabled": True})
        self.assertEqual(
            self.fake.mutations("system/setSpeakerB"),
            [(self.a, {"enable": "true"}, None)],
        )
        self.assertEqual(self.c.snapshot(self.a)["speakers"], {"a": True, "b": True})
        self.c.dispatch({**command, "channel": "a", "enabled": False})
        self.assertEqual(self.c.snapshot(self.a)["speakers"], {"a": False, "b": True})
        self.assertEqual(self.fake.mutations("main/setPower"), [])
        self.assertEqual(self.fake.mutations("main/setVolume"), [])
        # A physical front-panel change is observed on the next state poll.
        self.fake.demo.devices[self.a]["speakers"]["speaker_a"] = True
        self.assertEqual(self.c.snapshot(self.a)["speakers"], {"a": True, "b": True})

    def test_speaker_outputs_refuse_unsupported_standby_and_wrong_identity(
        self,
    ) -> None:
        self.c.state()
        command = {
            "action": "speaker",
            "ip": self.a,
            "device_id": self.a,
            "channel": "b",
            "enabled": True,
        }
        for changes in (
            {"enabled": "true"},
            {"channel": "c"},
            {"device_id": "wrong"},
            {"ip": self.y, "device_id": self.y},
        ):
            with self.subTest(changes=changes), self.assertRaises(Error):
                self.c.dispatch({**command, **changes})
        self.c.setting(self.a, "power", "standby")
        with self.assertRaisesRegex(Error, "eerst aan"):
            self.c.dispatch(command)
        self.c.setting(self.a, "power", "on")
        self.fake.overrides[self.a, "system/getDeviceInfo"] = {
            "device_id": "replacement"
        }
        with self.assertRaisesRegex(Error, "Apparaat-ID gewijzigd"):
            self.c.dispatch(command)
        self.assertEqual(self.fake.mutations("system/setSpeakerB"), [])

    def test_failed_speaker_read_is_not_reported_as_off_or_offline(self) -> None:
        self.c.state()
        self.fake.overrides[self.a, "system/getFuncStatus"] = Error("timeout")
        snapshot = self.c.snapshot(self.a)
        self.assertTrue(snapshot["online"])
        self.assertEqual(snapshot["speakers"], {"a": None, "b": None})
        self.assertIn("timeout", snapshot["speaker_error"])
        with self.assertRaises(Error):
            self.c.dispatch(
                {
                    "action": "speaker",
                    "ip": self.a,
                    "device_id": self.a,
                    "channel": "b",
                    "enabled": True,
                }
            )
        self.assertEqual(self.fake.mutations("system/setSpeakerB"), [])

    def test_speaker_command_requires_readback_confirmation(self) -> None:
        self.c.state()
        self.fake.overrides[self.a, "system/setSpeakerB"] = {"response_code": 0}
        with self.assertRaisesRegex(Error, "niet bevestigd"):
            self.c.dispatch(
                {
                    "action": "speaker",
                    "ip": self.a,
                    "device_id": self.a,
                    "channel": "b",
                    "enabled": True,
                }
            )

    def test_speaker_names_persist_by_identity_and_do_not_switch_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            live = Controller(False, path)
            live.api = self.fake
            live.add(self.a)
            live.add(self.y)
            live.state()
            self.fake.calls.clear()
            names = {self.a: {"a": " Binnen ", "b": "Terras"}}
            live.dispatch({"action": "settings", "speaker_names": names})
            self.assertFalse(any("/set" in path for _, path, _, _ in self.fake.calls))
            recovered = Controller(False, path)
            recovered.api = self.fake
            self.assertEqual(
                recovered.snapshot(self.a)["speaker_names"],
                {"a": "Binnen", "b": "Terras"},
            )
            new = "192.168.99.17"
            self.fake.demo.devices[new] = self.fake.demo.devices.pop(self.a)
            self.fake.overrides[new, "system/getDeviceInfo"] = {
                "model_name": "R-N602",
                "device_id": self.a,
            }
            recovered.add(new)
            recovered.state()
            self.assertEqual(recovered.snapshot(new)["speaker_names"]["b"], "Terras")
            for invalid in (
                [],
                {self.y: {"a": "No"}},
                {self.a: {"x": "No"}},
                {self.a: {"b": 12}},
                {self.a: {"b": "x" * 41}},
            ):
                with self.subTest(invalid=invalid), self.assertRaises(Error):
                    recovered.dispatch({"action": "settings", "speaker_names": invalid})
            self.assertEqual(recovered.snapshot(new)["speaker_names"]["b"], "Terras")
            recovered.dispatch(
                {"action": "settings", "speaker_names": {self.a: {"b": ""}}}
            )
            self.assertEqual(
                recovered.snapshot(new)["speaker_names"]["b"], "Speakers B"
            )

    def test_quick_link_incremental_unlink_keeps_other_room(self) -> None:
        self.c.dispatch({"action": "quicklink", "leader": self.a, "peer": self.b})
        gid = self.c.topology()[self.a]["group_id"]
        self.c.quick_link(self.a, self.y)
        self.assertEqual(set(clients(self.c.topology()[self.a])), {self.b, self.y})
        self.assertEqual(self.c.topology()[self.a]["group_id"], gid)
        self.c.quick_link(self.a, self.b, remove=True)
        self.assertEqual(clients(self.c.topology()[self.a]), [self.y])
        self.assertEqual(self.c.topology()[self.b]["role"], "none")
        self.assertEqual(self.c.topology()[self.y]["group_id"], gid)
        self.c.quick_link(self.a, self.y, remove=True)
        self.assertEqual(self.c.topology()[self.a]["role"], "none")

    def test_quick_link_refuses_room_in_other_group(self) -> None:
        self.c.group(self.a, [self.b])
        with self.assertRaisesRegex(Error, "andere groep"):
            self.c.quick_link(self.r, self.b)
        self.assertEqual(clients(self.c.topology()[self.a]), [self.b])
        with self.assertRaisesRegex(Error, "andere ruimte"):
            self.c.quick_link(self.a, self.a)
        with self.assertRaisesRegex(Error, "niet gekoppeld"):
            self.c.quick_link(self.a, self.y, remove=True)
        self.assertIn("al gekoppeld", self.c.quick_link(self.a, self.b))

    def test_quick_link_failure_rolls_back_new_room(self) -> None:
        self.c.group(self.a, [self.b])
        self.fake.overrides[self.a, "dist/startDistribution"] = Error("network")
        with self.assertRaisesRegex(Error, "herstel geprobeerd"):
            self.c.quick_link(self.a, self.y)
        top = self.c.topology()
        self.assertEqual(clients(top[self.a]), [self.b])
        self.assertEqual(top[self.y]["role"], "none")

    def single_source(self, ip: str) -> None:
        for key, device in self.fake.demo.devices.items():
            device["status"]["power"] = "on" if key == ip else "standby"

    def test_media_rejects_competing_sources_and_stale_context(self) -> None:
        action = {
            "action": "radio_select",
            "ip": self.a,
            "kind": "preset",
            "name": "Demo Lounge",
        }
        self.fake.calls.clear()
        with self.assertRaisesRegex(Error, "Meerdere actieve bronnen"):
            self.c.dispatch(action)
        with self.assertRaisesRegex(Error, "Meerdere actieve bronnen"):
            self.c.dispatch({"action": "playback", "ip": self.a, "command": "pause"})
        self.single_source(self.a)
        observed = self.c.state()["power_context"]
        self.fake.demo.devices[self.b]["status"]["power"] = "on"
        with self.assertRaisesRegex(Error, "Spelerstatus gewijzigd"):
            self.c.dispatch({**action, "power_context": observed})
        self.assertEqual(self.fake.mutations("netusb/recallPreset"), [])
        self.assertEqual(self.fake.mutations("netusb/setPlayback"), [])
        self.single_source(self.a)
        self.c.dispatch({**action, "power_context": observed})
        self.assertEqual(len(self.fake.mutations("netusb/recallPreset")), 1)

    def test_playback_checks_capability_before_sending(self) -> None:
        self.single_source(self.a)
        self.c.setting(self.a, "source", "spotify")
        self.fake.overrides[self.a, "netusb/getPlayInfo"] = {
            "input": "spotify",
            "attribute": 5,
        }
        self.c.dispatch({"action": "playback", "ip": self.a, "command": "pause"})
        self.assertEqual(
            self.fake.mutations("netusb/setPlayback"),
            [(self.a, {"playback": "pause"}, None)],
        )
        with self.assertRaisesRegex(Error, "niet ondersteund"):
            self.c.dispatch({"action": "playback", "ip": self.a, "command": "next"})
        with self.assertRaisesRegex(Error, "Ongeldige"):
            self.c.dispatch({"action": "playback", "ip": self.a, "command": "seek"})
        self.c.setting(self.a, "source", "phono")
        with self.assertRaisesRegex(Error, "Geen geschikte"):
            self.c.dispatch({"action": "playback", "ip": self.a, "command": "pause"})
        self.assertEqual(len(self.fake.mutations("netusb/setPlayback")), 1)

    def test_radio_edit_moves_real_slots_and_removes_without_playing(self) -> None:
        self.single_source(self.a)
        entries = self.fake.demo.devices[self.a]["radio_presets"]
        entries[1] = {"input": "unknown", "text": ""}
        entries[3] = {"input": "spotify", "text": "Other source"}
        snapshot = [[r["input"], r["text"]] for r in entries]
        self.fake.calls.clear()
        self.c.dispatch(
            {
                "action": "radio_move",
                "ip": self.a,
                "from": 1,
                "to": 3,
                "snapshot": snapshot,
            }
        )
        self.assertEqual(
            self.fake.mutations("netusb/movePreset"),
            [(self.a, {"from": 1, "to": 3}, None)],
        )
        self.assertEqual(
            [r["text"] for r in entries[:4]],
            ["", "Demo News", "Demo Lounge", "Other source"],
        )
        with self.assertRaisesRegex(Error, "Favorieten gewijzigd"):
            self.c.dispatch(
                {
                    "action": "radio_remove",
                    "ip": self.a,
                    "from": 3,
                    "snapshot": snapshot,
                }
            )
        snapshot = [[r["input"], r["text"]] for r in entries]
        self.c.dispatch(
            {"action": "radio_remove", "ip": self.a, "from": 2, "snapshot": snapshot}
        )
        self.assertEqual(entries[1], {"input": "unknown", "text": ""})
        self.assertEqual(entries[3]["text"], "Other source")
        self.assertEqual(
            self.fake.mutations("netusb/clearPreset"), [(self.a, {"num": 2}, None)]
        )
        self.assertEqual(self.fake.mutations("netusb/recallPreset"), [])

    def test_radio_edit_rejects_nonradio_crossing_and_unconfirmed_write(self) -> None:
        self.single_source(self.a)
        entries = self.fake.demo.devices[self.a]["radio_presets"]
        entries[1] = {"input": "spotify", "text": "Other source"}
        snapshot = [[r["input"], r["text"]] for r in entries]
        request = {
            "action": "radio_move",
            "ip": self.a,
            "from": 1,
            "to": 3,
            "snapshot": snapshot,
        }
        self.fake.calls.clear()
        with self.assertRaisesRegex(Error, "andere Yamaha-presets"):
            self.c.dispatch(request)
        self.assertEqual(self.fake.mutations("netusb/movePreset"), [])
        with self.assertRaisesRegex(Error, "Ongeldige favoriet"):
            self.c.dispatch({**request, "to": 2})
        entries[1] = {"input": "unknown", "text": ""}
        request["snapshot"] = [[r["input"], r["text"]] for r in entries]
        self.fake.overrides[self.a, "netusb/movePreset"] = {"response_code": 0}
        with self.assertRaisesRegex(Error, "niet bevestigd"):
            self.c.dispatch(request)
        self.assertEqual(len(self.fake.mutations("netusb/movePreset")), 1)

    def test_radio_uses_original_slot_index_and_prevents_stale_selection(self) -> None:
        self.single_source(self.a)
        self.fake.overrides[self.a, "netusb/getRecentInfo"] = {
            "recent_info": [
                {"input": "unknown", "text": ""},
                {"input": "net_radio", "text": "Test FM"},
            ]
        }
        self.fake.overrides[self.a, "netusb/getPresetInfo"] = {
            "preset_info": [
                {"input": "net_radio", "text": "Other FM"},
                {"input": "net_radio", "text": "Test FM"},
            ]
        }
        for kind, command in (
            ("recent", "recallRecentItem"),
            ("preset", "recallPreset"),
        ):
            self.c.dispatch(
                {
                    "action": "radio_select",
                    "ip": self.a,
                    "kind": kind,
                    "name": "Test FM",
                }
            )
            self.assertEqual(
                self.fake.mutations("netusb/" + command)[-1],
                (self.a, {"zone": "main", "num": 2}, None),
            )
        with self.assertRaisesRegex(Error, "niet uniek"):
            self.c.dispatch(
                {
                    "action": "radio_select",
                    "ip": self.a,
                    "kind": "recent",
                    "name": "Stale",
                }
            )
        with self.assertRaisesRegex(Error, "Onbekend stationstype"):
            self.c.dispatch({"action": "radio_select", "ip": self.a, "kind": "invalid"})
        self.assertEqual(len(self.fake.mutations("netusb/recallRecentItem")), 1)

    def test_radio_save_duplicate_full_and_first_empty_slot(self) -> None:
        self.single_source(self.a)
        self.fake.overrides[self.a, "netusb/getPlayInfo"] = {
            "input": "net_radio",
            "playback": "play",
            "artist": "Test FM",
        }
        self.fake.overrides[self.a, "netusb/getPresetInfo"] = {
            "preset_info": [
                {"input": "net_radio", "text": "Other FM"},
                {"input": "unknown", "text": ""},
                {"input": "unknown", "text": ""},
            ]
        }
        action = {"action": "radio_save", "ip": self.a}
        self.c.dispatch(action)
        self.assertEqual(
            self.fake.mutations("netusb/storePreset"), [(self.a, {"num": 2}, None)]
        )
        self.fake.overrides[self.a, "netusb/getPresetInfo"] = {
            "preset_info": [{"input": "net_radio", "text": "test fm (Dutch)"}]
        }
        self.assertIn("al opgeslagen", self.c.dispatch(action))
        self.fake.overrides[self.a, "netusb/getPresetInfo"] = {
            "preset_info": [{"input": "spotify", "text": "Other"}]
        }
        with self.assertRaisesRegex(Error, "Geen vrije"):
            self.c.dispatch(action)
        self.fake.overrides[self.a, "netusb/getPlayInfo"] = {
            "input": "net_radio",
            "playback": "pause",
        }
        with self.assertRaisesRegex(Error, "Start eerst"):
            self.c.dispatch(action)
        self.c.setting(self.a, "source", "spotify")
        with self.assertRaisesRegex(Error, "Net Radio"):
            self.c.dispatch(action)
        self.assertEqual(len(self.fake.mutations("netusb/storePreset")), 1)

    def test_radio_save_limits_eight_radio_entries_not_yamaha_slot_number(self) -> None:
        self.single_source(self.a)
        entries = self.fake.demo.devices[self.a]["radio_presets"]
        for i in range(7):
            entries[i + 2] = {"input": "net_radio", "text": f"Station {i + 1}"}
        entries[0] = {"input": "spotify", "text": "Other source"}
        entries[1] = {"input": "unknown", "text": ""}
        self.fake.overrides[self.a, "netusb/getPlayInfo"] = {
            "input": "net_radio",
            "playback": "play",
            "artist": "New station",
        }
        action = {"action": "radio_save", "ip": self.a}
        self.fake.calls.clear()
        self.c.dispatch(action)
        self.assertEqual(
            self.fake.mutations("netusb/storePreset"), [(self.a, {"num": 2}, None)]
        )
        # Confirm the eighth radio entry, as the real firmware would.
        entries[1] = {"input": "net_radio", "text": "New station"}
        self.assertIn("al opgeslagen", self.c.dispatch(action))
        self.fake.overrides[self.a, "netusb/getPlayInfo"] = {
            "input": "net_radio",
            "playback": "play",
            "artist": "Ninth station",
        }
        with self.assertRaisesRegex(Error, "Maximaal 8 radiofavorieten"):
            self.c.dispatch(action)
        self.assertEqual(len(self.fake.mutations("netusb/storePreset")), 1)
        self.c.dispatch(
            {
                "action": "radio_remove",
                "ip": self.a,
                "from": 2,
                "snapshot": [[r["input"], r["text"]] for r in entries],
            }
        )
        self.c.dispatch(action)
        self.assertEqual(len(self.fake.mutations("netusb/storePreset")), 2)
        self.assertEqual(entries[0], {"input": "spotify", "text": "Other source"})

    def test_relative_group_volume_clamps_delta_and_skips_standby(self) -> None:
        self.c.dispatch(
            {"action": "groupvol", "ips": [self.a, self.y, self.z, self.a], "delta": 1}
        )
        self.assertEqual(self.c.ready(self.a)["status"]["volume"], 30)
        self.assertEqual(self.c.ready(self.y)["status"]["volume"], 12)
        self.assertEqual(self.c.ready(self.z)["status"]["volume"], 12)

    def test_http_manual_name_refresh_and_failed_name_identity(self) -> None:
        srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.c))
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        base = f"http://127.0.0.1:{srv.server_port}"
        try:
            self.fake.demo.devices[self.a]["room_name"] = "Changed on iOS"
            with urlopen(base + "/api/state") as resp:
                current = json.load(resp)
            self.assertEqual(current["devices"][0]["name"], "Living room")
            with urlopen(base + "/api/state?refresh_names=1") as resp:
                fresh = json.load(resp)
            self.assertEqual(fresh["devices"][0]["name"], "Changed on iOS")
            self.assertEqual(current["settings_context"], fresh["settings_context"])
            self.fake.overrides[self.b, "system/getDeviceInfo"] = Error("offline")
            with self.assertRaises(HTTPError) as err:
                urlopen(
                    Request(
                        base + "/api/action",
                        data=json.dumps(
                            {
                                "action": "settings",
                                "settings_context": fresh["settings_context"],
                                "name_edits": self.name_edits(self.c, {self.b: "New"}),
                            }
                        ).encode(),
                        headers={"X-Home-Token": fresh["token"]},
                    )
                )
            self.assertEqual(err.exception.code, 400)
            self.assertEqual(json.load(err.exception)["failed_name_ip"], self.b)
            self.assertEqual(self.fake.mutations("system/setNameText"), [])
        finally:
            srv.shutdown()
            srv.server_close()
            t.join()

    def test_http_media_and_request_validation(self) -> None:
        self.fake.overrides[self.a, "netusb/getPlayInfo"] = {"track": "Test song"}
        self.fake.overrides[self.a, "netusb/getRecentInfo"] = {
            "recent_info": [{"text": "Test FM"}]
        }
        self.fake.overrides[self.a, "netusb/getPresetInfo"] = {"preset_info": []}
        srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.c))
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        base = f"http://127.0.0.1:{srv.server_port}"
        try:
            with urlopen(base + "/api/state") as resp:
                token = json.load(resp)["token"]
            with urlopen(base + "/api/now-playing?ip=" + self.a) as resp:
                self.assertEqual(json.load(resp)["track"], "Test song")
            with urlopen(base + "/api/radio-list?ip=" + self.a) as resp:
                self.assertEqual(json.load(resp)["recent"][0]["text"], "Test FM")
            for path, code in (
                ("/api/now-playing?ip=unknown", 400),
                ("/api/radio-list?ip=unknown", 400),
                ("/missing", 404),
            ):
                with self.assertRaises(HTTPError) as err:
                    urlopen(base + path)
                self.assertEqual(err.exception.code, code)
            with self.assertRaises(HTTPError) as err:
                urlopen(Request(base, headers={"Host": "example.com"}))
            self.assertEqual(err.exception.code, 403)
            for data, headers, code in (
                (b"{}", {"Origin": "http://example.com"}, 403),
                (b"not-json", {}, 400),
                (b"", {}, 400),
            ):
                with self.assertRaises(HTTPError) as err:
                    urlopen(
                        Request(
                            base + "/api/action",
                            data=data,
                            headers={"X-Home-Token": token, **headers},
                        )
                    )
                self.assertEqual(err.exception.code, code)
        finally:
            srv.shutdown()
            srv.server_close()
            t.join()
