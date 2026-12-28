"""Source selection and Spotify readiness tests; no physical Yamaha transport."""

import unittest
from unittest.mock import patch

from home_audio.types import ZERO, Error, JsonObject
from server import Controller
from test_business import RecordedTransport


class SourceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.c = Controller(True)
        self.fake = RecordedTransport()
        self.c.api = self.fake
        self.a, self.b, self.r, self.y, self.z = self.fake.demo.devices
        self.c.state()
        for ip, d in self.fake.demo.devices.items():
            d["status"]["power"] = "on" if ip == self.a else "standby"
        self.fake.calls.clear()
        sleeper = patch("home_audio.sources.time.sleep", return_value=None)
        sleeper.start()
        self.addCleanup(sleeper.stop)

    def select(self, source: str, ip: str | None = None, menu: str = "player") -> str:
        return self.c.dispatch(
            {
                "action": "device",
                "kind": "source",
                "ip": ip or self.a,
                "value": source,
                "menu": menu,
                "power_context": self.c.state()["power_context"],
            }
        )

    def writes(self) -> list[tuple[str, str]]:
        return [
            (ip, path)
            for ip, path, _, _ in self.fake.calls
            if "/set" in path or "/start" in path
        ]

    def test_menu_preferred_supported_sources_and_phono(self) -> None:
        d = self.fake.demo.devices[self.a]
        d["inputs"] = [
            "phono",
            "tidal",
            "spotify",
            "net_radio",
            "airplay",
            "mc_link",
            "napster",
            "cd",
            "qobuz",
            "usb",
            "tidal",
        ]
        self.c.meta.clear()
        menus = self.c.state()["source_menus"]
        expected = ["net_radio", "spotify", "phono", "tidal", "cd", "qobuz", "usb"]
        self.assertEqual(menus["player"], expected)
        self.assertEqual(menus["now_playing"], expected)
        d["status"]["input"] = "phono"
        self.assertEqual(self.c.state()["source_menus"]["now_playing"], [])
        self.assertEqual(self.c.state()["source_menus"]["player"], expected)
        self.fake.calls.clear()
        with self.assertRaisesRegex(Error, "Bron niet beschikbaar"):
            self.select("spotify", menu="now_playing")
        self.assertEqual(self.writes(), [])

    def test_linked_menu_and_follower_rejection(self) -> None:
        self.c.group(self.a, [self.b])
        self.fake.demo.devices[self.a]["inputs"] += [
            "juke",
            "qobuz",
            "tidal",
            "deezer",
            "usb",
        ]
        self.c.meta.clear()
        menus = self.c.state()["source_menus"]
        self.assertEqual(menus["ip"], self.a)
        self.assertIn("cd", menus["player"])
        self.assertEqual(
            menus["now_playing"],
            [
                "net_radio",
                "spotify",
                "juke",
                "qobuz",
                "tidal",
                "deezer",
                "server",
                "bluetooth",
                "usb",
            ],
        )
        self.fake.calls.clear()
        for source, ip, menu in (
            ("spotify", self.b, "player"),
            ("airplay", self.a, "player"),
            ("napster", self.a, "player"),
            ("cd", self.a, "now_playing"),
        ):
            with self.assertRaises(Error):
                self.select(source, ip, menu)
        self.assertEqual(self.writes(), [])
        self.select("cd")
        self.assertEqual(self.fake.demo.devices[self.a]["status"]["input"], "cd")

    def test_ambiguous_stale_and_fresh_capability_rejection(self) -> None:
        observed = self.c.state()["power_context"]
        self.fake.demo.devices[self.b]["status"]["power"] = "on"
        self.assertIsNone(self.c.state()["source_menus"])
        with self.assertRaises(Error):
            self.select("spotify")
        self.fake.demo.devices[self.b]["status"]["power"] = "standby"
        self.fake.demo.devices[self.a]["status"]["input"] = "airplay"
        with self.assertRaisesRegex(Error, "Spelerstatus gewijzigd"):
            self.c.dispatch(
                {
                    "action": "device",
                    "kind": "source",
                    "ip": self.a,
                    "value": "spotify",
                    "power_context": observed,
                }
            )
        self.fake.demo.devices[self.a]["inputs"].remove("spotify")
        with self.assertRaisesRegex(Error, "Bron niet beschikbaar"):
            self.select("spotify")
        self.assertEqual(self.writes(), [])

    def test_spotify_waits_for_confirmed_input_and_flag_and_plays_once(self) -> None:
        original = self.fake
        reads: list[JsonObject] = []

        def delayed(
            ip: str,
            path: str,
            params: JsonObject | None = None,
            body: JsonObject | None = None,
        ) -> JsonObject:
            result = original(ip, path, params, body)
            if path == "netusb/getPlayInfo":
                reads.append(result)
                if len(reads) == 1:
                    return {"input": "net_radio", "attribute": 1}
                if len(reads) == 2:
                    return {"input": "spotify", "attribute": 0}
            return result

        self.c.api = delayed
        self.select("spotify", menu="now_playing")
        self.assertGreaterEqual(len(reads), 5)
        self.assertEqual(
            self.fake.mutations("netusb/setPlayback"),
            [(self.a, {"playback": "play"}, None)],
        )
        self.assertEqual(self.fake.demo.devices[self.a]["spotify_playback"], "play")
        self.fake.demo.devices[self.a]["spotify_playback"] = "pause"
        self.fake.calls.clear()
        self.c.state()
        self.select("spotify")
        self.assertEqual(self.writes(), [])

    def test_external_spotify_and_timeout_never_play(self) -> None:
        d = self.fake.demo.devices[self.a]
        d["status"]["input"] = "spotify"
        d["spotify_playback"] = "pause"
        self.c.state()
        self.assertEqual(self.writes(), [])
        d["status"]["input"] = "net_radio"
        self.fake.overrides[self.a, "netusb/getPlayInfo"] = {
            "input": "spotify",
            "attribute": 0,
        }
        with self.assertRaisesRegex(Error, "Spotify is nog niet klaar"):
            self.select("spotify")
        self.assertEqual(self.fake.mutations("netusb/setPlayback"), [])
        self.assertEqual(len(self.fake.mutations("main/setInput")), 1)

    def test_unconfirmed_playback_never_retries_mutation(self) -> None:
        self.fake.overrides[self.a, "netusb/getPlayInfo"] = {
            "input": "spotify",
            "attribute": 1,
            "playback": "stop",
        }
        with self.assertRaisesRegex(Error, "Spotify-afspelen niet bevestigd"):
            self.select("spotify")
        self.assertEqual(len(self.fake.mutations("netusb/setPlayback")), 1)

    def test_external_source_change_during_readiness_aborts(self) -> None:
        original = self.fake

        def changed(
            ip: str,
            path: str,
            params: JsonObject | None = None,
            body: JsonObject | None = None,
        ) -> JsonObject:
            result = original(ip, path, params, body)
            if path == "netusb/getPlayInfo":
                self.fake.demo.devices[self.a]["status"]["input"] = "airplay"
            return result

        self.c.api = changed
        with self.assertRaisesRegex(Error, "Spelerstatus gewijzigd"):
            self.select("spotify")
        self.assertEqual(self.fake.mutations("netusb/setPlayback"), [])

    def test_explicit_preset_and_resume_start_after_verified_group(self) -> None:
        for ip, gid in ((self.b, "B" * 32), (self.z, "C" * 32)):
            self.fake.demo.devices[ip]["dist"].update(
                group_id=gid, role="client", client_list=[]
            )
        self.fake.demo.devices[self.a]["status"]["input"] = "airplay"
        self.c.dispatch(
            {
                "action": "save_preset",
                "preset": {
                    "id": "preset_1",
                    "name": "Music",
                    "icon": "music",
                    "rooms": [
                        {"device_id": self.a, "source": "spotify"},
                        {"device_id": self.b, "source": ""},
                    ],
                },
            }
        )
        self.fake.calls.clear()
        self.c.dispatch({"action": "activate_preset", "id": "preset_1"})
        writes = self.writes()
        self.assertLess(
            writes.index((self.b, "dist/setClientInfo")),
            writes.index((self.b, "main/setPower")),
        )
        self.assertLess(
            writes.index((self.a, "dist/startDistribution")),
            writes.index((self.a, "netusb/setPlayback")),
        )
        self.assertNotIn((self.z, "dist/setClientInfo"), writes)
        self.assertEqual(self.fake.demo.devices[self.z]["dist"]["group_id"], "C" * 32)
        self.c.dispatch(
            {
                "action": "dashboard_power",
                "dashboard_context": self.c.state()["dashboard_context"],
            }
        )
        self.assertEqual(self.fake.demo.devices[self.b]["dist"]["group_id"], ZERO)
        self.fake.demo.devices[self.a]["spotify_playback"] = "pause"
        self.fake.calls.clear()
        self.c.state()
        self.assertEqual(self.writes(), [])
        self.c.dispatch(
            {
                "action": "dashboard_power",
                "dashboard_context": self.c.state()["dashboard_context"],
            }
        )
        self.assertEqual(len(self.fake.mutations("netusb/setPlayback")), 1)
        self.assertLess(
            self.writes().index((self.a, "dist/startDistribution")),
            self.writes().index((self.a, "netusb/setPlayback")),
        )
