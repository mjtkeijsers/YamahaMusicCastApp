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
        elif path == "netusb/getPlayInfo":
            out = {"artist": "", "track": "Demo internetradio", "playback": "play"}
        elif path == "netusb/setPlayback":
            pass
        else:
            raise Error("Onbekend demo-eindpunt: " + path)
        return json.loads(json.dumps({"response_code": 0, **out}))
