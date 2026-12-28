"""Simulate Yamaha's shared browse cursor and catalogue, not HTTP internals."""

import json
import threading
import unittest
from http.server import ThreadingHTTPServer
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from home_audio.radio_search import radio_search, verified_radio_search
from home_audio.types import Error, JsonObject
from server import Controller, make_handler


class Catalogue:
    def __init__(self) -> None:
        self.layer = 0
        self.results = [f"Christmas FM {i}" for i in range(12)]
        self.searches: list[str] = []
        self.played: list[str] = []
        self.power = "on"
        self.source = "net_radio"
        self.supported = True
        self.change_results = False
        self.categories = ["By Location", "By Language", "By Genre"]
        self.active_rows: list[tuple[str, int]] = []
        self.calls: list[str] = []

    def __call__(
        self,
        ip: str,
        path: str,
        params: JsonObject | None = None,
        body: JsonObject | None = None,
    ) -> JsonObject:
        p = params or {}
        self.calls.append(path)
        if path == "main/getStatus":
            return {"power": self.power, "input": self.source}
        if path == "netusb/getListInfo":
            rows: list[tuple[str, int]]
            if self.layer == 0:
                rows = [("Radio", 2), ("Podcasts", 2)]
            elif self.layer == 1:
                rows = [("Popular", 2), ("Search", 10 if self.supported else 2)]
            else:
                stations = [
                    (x, 84) for x in self.results if self.searches[-1] in x.casefold()
                ]
                if self.change_results:
                    stations.reverse()
                rows = [(x, 2) for x in self.categories] + stations
                self.active_rows = rows
            offset = p["index"]
            # The physical R-N602 rejects non-page-aligned getListInfo requests.
            if offset % 8:
                raise Error("Yamaha-code 4")
            return {
                "input": "net_radio",
                "menu_layer": self.layer,
                "max_line": len(rows),
                "index": offset,
                "menu_name": f"menu-{self.layer}",
                "list_info": [
                    {
                        "text": name,
                        "attribute": attr,
                        "thumbnail": "http://static.airable.io:80/09/76/877062.png"
                        if attr & 4
                        else "",
                    }
                    for name, attr in rows[offset : offset + 8]
                ],
            }
        if path == "netusb/setListControl":
            if p["type"] == "play":
                assert p["zone"] == "main"
            else:
                assert "zone" not in p
            if p["type"] == "return":
                self.layer -= 1
            elif p["type"] == "select":
                if self.layer != 0 or p["index"] != 0:
                    raise AssertionError(p)
                self.layer = 1
            elif p["type"] == "play":
                name, attr = self.active_rows[p["index"]]
                assert attr & 4
                self.played.append(name)
            return {}
        if path == "netusb/setSearchString":
            assert body and body["index"] == 1 and self.layer == 1
            self.searches.append(body["string"])
            self.layer = 2
            return {}
        raise AssertionError(path)


class RadioSearchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.c = Controller(demo=True)
        self.fake = Catalogue()
        self.c.api = self.fake
        self.ip = next(iter(self.c.cfg["devices"]))

    def search(self, **kwargs: Any) -> JsonObject:
        return radio_search(self.c, {"ip": self.ip, "query": "CHRISTMAS", **kwargs})

    def test_paged_catalogue_search_normalizes_case_without_playing(self) -> None:
        first = self.search()
        self.assertEqual(len(first["results"]), 5)
        self.assertEqual(first["results"][0]["index"], 3)
        self.assertEqual(
            first["results"][0]["thumbnail"],
            "http://static.airable.io:80/09/76/877062.png",
        )
        self.assertEqual(first["results"][0]["text"], "Christmas FM 0")
        self.assertEqual(first["next"], 8)
        second = self.search(offset=8)
        self.assertEqual([x["index"] for x in second["results"]], list(range(8, 15)))
        self.assertIsNone(second["next"])
        self.assertEqual(self.fake.searches, ["christmas", "christmas"])
        self.assertEqual(self.fake.played, [])
        self.assertEqual(self.search(query="lounge")["results"], [])

    def test_select_replays_search_and_checks_station_identity(self) -> None:
        self.search()
        self.fake.layer = 0
        self.search(operation="play", offset=12, name="Christmas FM 9")
        self.assertEqual(self.fake.played, ["Christmas FM 9"])
        self.fake.change_results = True
        with self.assertRaisesRegex(Error, "Radiolijst gewijzigd"):
            self.search(operation="play", offset=12, name="Christmas FM 9")
        self.assertEqual(len(self.fake.played), 1)

    def test_play_last_station_on_partial_page_uses_absolute_index(self) -> None:
        self.search(operation="play", offset=14, name="Christmas FM 11")
        self.assertEqual(self.fake.played, ["Christmas FM 11"])
        with self.assertRaisesRegex(Error, "Radiolijst gewijzigd"):
            self.search(operation="play", offset=15, name="Christmas FM 12")
        self.assertEqual(len(self.fake.played), 1)

    def test_no_search_capability_does_not_play_or_change_source(self) -> None:
        self.fake.supported = False
        with self.assertRaisesRegex(Error, "radiozoekfunctie"):
            self.search()
        self.assertEqual(self.fake.searches, [])
        self.assertEqual(self.fake.played, [])
        self.fake.source = "spotify"
        with self.assertRaisesRegex(Error, "Net Radio"):
            self.search()

    def test_invalid_queries_and_stale_offset_rejected(self) -> None:
        for inputs in (
            {"query": ""},
            {"query": ["christmas"]},
            {"offset": -1},
            {"offset": 3},
            {"offset": True},
            {"operation": "delete"},
        ):
            with self.subTest(inputs=inputs), self.assertRaises(Error):
                self.search(**inputs)
        self.assertEqual(self.fake.calls.count("netusb/setSearchString"), 0)
        with self.assertRaisesRegex(Error, "Radiolijst gewijzigd"):
            self.search(offset=104)
        self.assertEqual(self.fake.played, [])

    def test_same_search_flow_accepts_soundbar_without_model_check(self) -> None:
        self.ip = list(self.c.cfg["devices"])[-1]
        self.assertEqual(self.search()["results"][0]["text"], "Christmas FM 0")
        self.search(operation="play", offset=3, name="Christmas FM 0")
        self.assertEqual(self.fake.played, ["Christmas FM 0"])

    def test_competing_sources_reject_verified_search(self) -> None:
        c = Controller(demo=True)
        c.state()
        ip = next(iter(c.cfg["devices"]))
        with self.assertRaisesRegex(Error, "Meerdere actieve bronnen"):
            verified_radio_search(c, {"ip": ip, "query": "lounge"})

    def test_play_rechecks_scope_after_selecting_result(self) -> None:
        def reject() -> str:
            raise Error("Spelerstatus gewijzigd; probeer opnieuw.")

        with self.assertRaisesRegex(Error, "Spelerstatus gewijzigd"):
            radio_search(
                self.c,
                {
                    "ip": self.ip,
                    "query": "christmas",
                    "operation": "play",
                    "offset": 3,
                    "name": "Christmas FM 0",
                },
                reject,
            )
        self.assertEqual(self.fake.played, [])

    def test_demo_can_search_play_and_save_a_new_station(self) -> None:
        c = Controller(demo=True)
        ip = next(iter(c.cfg["devices"]))
        for room in c.cfg["devices"]:
            c.api(room, "main/setPower", {"power": "on" if room == ip else "standby"})
        c.state()
        results = verified_radio_search(c, {"ip": ip, "query": "christmas"})["results"]
        self.assertEqual(len(results), 3)
        station = results[-1]
        verified_radio_search(
            c,
            {
                "ip": ip,
                "query": "christmas",
                "operation": "play",
                "offset": station["index"],
                "name": station["text"],
            },
        )
        self.assertEqual(c.api(ip, "netusb/getPlayInfo")["artist"], station["text"])
        c.dispatch({"action": "radio_save", "ip": ip})
        self.assertEqual(
            c.api(ip, "netusb/getPresetInfo")["preset_info"][3]["text"], station["text"]
        )

    def test_http_search_requires_token_and_local_origin(self) -> None:
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.c))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"
        # The test catalogue implements search only, so obtain the token from
        # a real demo controller's state on a separate handler instead.
        request = Request(base + "/api/radio-search", data=b"{}", method="POST")
        with self.assertRaises(HTTPError) as rejected:
            urlopen(request)
        self.assertEqual(rejected.exception.code, 403)

    def test_http_search_returns_real_demo_results(self) -> None:
        c = Controller(demo=True)
        ip = next(iter(c.cfg["devices"]))
        for room in c.cfg["devices"]:
            c.api(room, "main/setPower", {"power": "on" if room == ip else "standby"})
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(c))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"
        with urlopen(base + "/api/state") as state:
            token = json.load(state)["token"]
        data = json.dumps(
            {"ip": next(iter(c.cfg["devices"])), "query": "lounge"}
        ).encode()
        request = Request(
            base + "/api/radio-search",
            data=data,
            headers={
                "X-Home-Token": token,
                "Content-Type": "application/json",
                "Origin": base,
            },
        )
        with urlopen(request) as response:
            result = json.load(response)
        self.assertEqual(len(result["results"]), 2)
        request.add_header("Origin", "http://example.org")
        with self.assertRaises(HTTPError) as rejected:
            urlopen(request)
        self.assertEqual(rejected.exception.code, 403)
