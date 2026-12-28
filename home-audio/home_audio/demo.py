import json

from .types import ZERO, Error, JsonObject


class Demo:
    def __init__(self) -> None:
        self.devices: dict[str, JsonObject] = {}
        for i, model in enumerate(
            ["R-N602", "R-N602", "R-N402", "YAS-306", "YAS-306"], 1
        ):
            ip = f"192.168.99.{i}"
            inputs = ["net_radio", "spotify", "bluetooth", "server", "mc_link"] + (
                ["phono", "cd", "line1", "optical1"]
                if i <= 2
                else ["cd", "line1", "optical1"]
                if i == 3
                else ["tv", "analog", "optical"]
            )
            modes = (
                ["stereo", "music", "movie", "sports", "game", "tv_program"]
                if i >= 4
                else []
            )
            self.devices[ip] = {
                "model": model,
                "room_name": model + " · " + str(i),
                "inputs": inputs,
                "modes": modes,
                "speakers": {"speaker_a": True, "speaker_b": False} if i <= 3 else {},
                "status": {
                    "power": "on" if i < 4 else "standby",
                    "volume": 25 if i < 4 else 12,
                    "max_volume": 100 if i < 4 else 50,
                    "input": "net_radio",
                    "mute": False,
                    "sound_program": "stereo",
                },
                "dist": {"role": "none", "group_id": ZERO, "client_list": []},
                "spotify_playback": "stop",
                "radio_layer": 0,
                "radio_results": [],
                "radio_station": "Demo Lounge",
                "radio_presets": [
                    {"input": "net_radio", "text": name}
                    for name in ("Demo Lounge", "Demo Jazz", "Demo News")
                ]
                + [{"input": "unknown", "text": ""} for _ in range(37)],
                "radio_recent": ["Demo Lounge"],
            }

    def __call__(
        self,
        ip: str,
        path: str,
        params: JsonObject | None = None,
        body: JsonObject | None = None,
    ) -> JsonObject:
        d = self.devices[ip]
        p = params or {}
        b = body or {}
        s = d["status"]
        dist = d["dist"]
        out = {}
        if path == "system/getDeviceInfo":
            out = {
                "model_name": d["model"],
                "device_id": ip,
                "api_version": 1.17,
                "system_version": "demo",
            }
        elif path == "system/getFeatures":
            out = {
                "zone": [
                    {
                        "id": "main",
                        "func_list": ["power", "volume", "mute"]
                        + (["sound_program"] if d["modes"] else []),
                        "input_list": [{"id": i} for i in d["inputs"]],
                        "sound_program_list": d["modes"],
                        "range_step": [
                            {
                                "id": "volume",
                                "min": 0,
                                "max": 100 if not d["modes"] else 50,
                                "step": 1,
                            }
                        ],
                    }
                ],
                "distribution": {"server_zone_list": ["main"]},
            }
        elif path == "system/getNameText":
            if p.get("id") == "main":
                out = {"id": "main", "text": d["room_name"]}
            else:
                out = {"zone_list": [{"id": "main", "text": d["room_name"]}]}
        elif path == "system/setNameText":
            if b.get("id") != "main":
                raise Error("Ongeldige zone.")
            d["room_name"] = b["text"]
        elif path == "system/getFuncStatus":
            out = {"auto_power_standby": True, **d["speakers"]}
        elif path in ("system/setSpeakerA", "system/setSpeakerB"):
            channel = "speaker_a" if path.endswith("A") else "speaker_b"
            if channel not in d["speakers"] or s["power"] != "on":
                raise Error("Luidsprekeruitgang niet beschikbaar.")
            d["speakers"][channel] = p["enable"] == "true"
        elif path == "main/getStatus":
            out = s
        elif path == "main/getSoundProgramList":
            out = {"sound_program_list": d["modes"]}
        elif path == "dist/getDistributionInfo":
            out = dist
        elif path == "main/setPower":
            s["power"] = p["power"]
        elif path == "main/setVolume":
            s["volume"] = p["volume"]
        elif path == "main/setMute":
            s["mute"] = p["enable"] == "true"
        elif path == "main/setInput":
            if p["input"] == "spotify" and s["input"] != "spotify":
                d["spotify_playback"] = "stop"
            s["input"] = p["input"]
        elif path == "main/setSoundProgram":
            s["sound_program"] = p["program"]
        elif path == "dist/setClientInfo":
            dist.update(
                role="client" if b["group_id"] else "none",
                group_id=b["group_id"] or ZERO,
                client_list=[],
            )
            if b["group_id"]:
                s["input"] = "mc_link"
        elif path == "dist/setServerInfo":
            # Simulate the Yamaha API's incremental add/remove semantics.
            current = [item["ip_address"] for item in dist["client_list"]]
            requested = b.get("client_list", [])
            if not b["group_id"]:
                current = []
            elif b.get("type") == "remove":
                current = [item for item in current if item not in requested]
            elif b.get("type") == "add" and dist["group_id"] == b["group_id"]:
                current = list(dict.fromkeys([*current, *requested]))
            else:
                current = requested
            dist.update(
                role="server" if b["group_id"] else "none",
                group_id=b["group_id"] or ZERO,
                client_list=[{"ip_address": item} for item in current],
            )
        elif path == "dist/setGroupName":
            dist["group_name"] = b["name"] or d["room_name"]
        elif path in ("dist/startDistribution", "dist/stopDistribution"):
            pass
        elif path == "netusb/getListInfo":
            layer = d["radio_layer"]
            rows = (
                [{"text": "Radio", "attribute": 2}]
                if layer == 0
                else [{"text": "Search", "attribute": 10}]
                if layer == 1
                else [{"text": name, "attribute": 4} for name in d["radio_results"]]
            )
            index = p.get("index", 0)
            if index % 8:
                raise Error("Ongeldige aanvraag.")
            out = {
                "input": "net_radio",
                "menu_layer": layer,
                "max_line": len(rows),
                "index": index,
                "menu_name": ("NET RADIO", "Radio", "Search")[layer],
                "list_info": rows[index : index + p.get("size", 8)],
            }
        elif path == "netusb/setSearchString":
            query = b["string"].casefold()
            d["radio_results"] = [
                name
                for name in (
                    "Demo Lounge",
                    "Demo Christmas",
                    "Demo Jazz",
                    "Demo Christmas Classics",
                    "Demo Lounge Acoustic",
                    "Demo News",
                    "Demo Christmas Jazz",
                )
                if query in name.casefold()
            ]
            d["radio_layer"] = 2
        elif path == "netusb/setListControl":
            if p["type"] == "return":
                d["radio_layer"] = max(0, d["radio_layer"] - 1)
            elif p["type"] == "select":
                d["radio_layer"] = 1
            elif p["type"] == "play":
                name = d["radio_results"][p["index"]]
                d["radio_station"] = name
                d["radio_recent"] = list(dict.fromkeys([name, *d["radio_recent"]]))
        elif path == "netusb/getPresetInfo":
            out = {"preset_info": d["radio_presets"]}
        elif path == "netusb/getRecentInfo":
            out = {
                "recent_info": [
                    {"input": "net_radio", "text": name} for name in d["radio_recent"]
                ]
            }
        elif path == "netusb/storePreset":
            d["radio_presets"][p["num"] - 1] = {
                "input": "net_radio",
                "text": d["radio_station"],
            }
        elif path == "netusb/clearPreset":
            d["radio_presets"][p["num"] - 1] = {"input": "unknown", "text": ""}
        elif path == "netusb/movePreset":
            slots = d["radio_presets"]
            slots.insert(p["to"] - 1, slots.pop(p["from"] - 1))
        elif path == "netusb/recallPreset":
            d["radio_station"] = d["radio_presets"][p["num"] - 1]["text"]
        elif path == "netusb/recallRecentItem":
            d["radio_station"] = d["radio_recent"][p["num"] - 1]
        elif path == "netusb/getPlayInfo":
            out = {
                "input": s["input"],
                "artist": d["radio_station"],
                "track": "Demo internetradio",
                "playback": d["spotify_playback"]
                if s["input"] == "spotify"
                else "play",
                "attribute": 29,
            }
        elif path == "netusb/setPlayback":
            if s["input"] == "spotify" and p["playback"] in ("play", "pause"):
                d["spotify_playback"] = p["playback"]
        else:
            raise Error("Onbekend demo-eindpunt: " + path)
        return json.loads(json.dumps({"response_code": 0, **out}))
