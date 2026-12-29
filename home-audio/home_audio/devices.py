import concurrent.futures
import json
import threading
import time
from copy import deepcopy
from pathlib import Path
from typing import cast

from .demo import Demo
from .preset_config import normalize_preset_slots
from .speakers import speaker_snapshot
from .transport import call, local_ip
from .types import (
    ROOT,
    ZERO,
    Configuration,
    Error,
    JsonObject,
    Topology,
    YamahaTransport,
)
from .vinyl_art import art_revision


def ids(items: list[str | JsonObject]) -> list[str]:
    values = (
        x if isinstance(x, str) else x.get("id")
        for x in items
        if isinstance(x, (str, dict))
    )
    return [value for value in values if isinstance(value, str)]


def clients(d: JsonObject) -> list[str]:
    result: list[str] = []
    items = d.get("client_list", [])
    if not isinstance(items, list):
        raise Error("Ongeldige MusicCast-clientinformatie.")
    for item in items:
        value = (
            item
            if isinstance(item, str)
            else item.get("ip_address")
            if isinstance(item, dict)
            else None
        )
        if not isinstance(value, str):
            raise Error("Ongeldige MusicCast-clientinformatie.")
        result.append(value)
    return result


class DeviceController:
    def __init__(self, demo: bool = False, config: str | Path | None = None) -> None:
        self.demo = demo
        self.api: YamahaTransport = Demo() if demo else call
        self.config = Path(config or ROOT / "config.json")
        self.lock = threading.RLock()
        self.cfg: Configuration = {"devices": {}, "main": "", "satellite": ""}
        if demo:
            self.cfg["devices"] = {
                ip: {"name": name}
                for ip, name in zip(
                    cast(Demo, self.api).devices,
                    ["Main", "Satellite", "R-N402", "Soundbar 1", "Soundbar 2"],
                    strict=True,
                )
            }
            self.cfg.update(main="192.168.99.1", satellite="192.168.99.2")
        elif self.config.exists():
            self.cfg.update(cast(Configuration, json.loads(self.config.read_text())))
        normalize_preset_slots(self.cfg)
        self.meta: dict[str, JsonObject] = {}
        self.volume_step_times: dict[str, float] = {}

    def save(self) -> None:
        if not self.demo:
            tmp = self.config.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.cfg, indent=2))
            tmp.replace(self.config)

    def probe(self, ip: str) -> JsonObject:
        info = self.api(ip, "system/getDeviceInfo")
        f = self.api(ip, "system/getFeatures")
        z = next((x for x in f.get("zone", []) if x.get("id") == "main"), None)
        if not z or not info.get("model_name"):
            raise Error(f"{ip}: geen ondersteunde Yamaha hoofdzone.")
        try:
            names = self.api(ip, "system/getNameText")
        except Error:
            names = {}
        labels = {
            x["id"]: x.get("text", x["id"])
            for x in names.get("input_list", [])
            if "id" in x
        }
        room = next(
            (
                x.get("text")
                for x in names.get("zone_list", [])
                if x.get("id") == "main"
            ),
            None,
        )
        modes = ids(z.get("sound_program_list", []))
        try:
            actual = ids(
                self.api(ip, "main/getSoundProgramList").get("sound_program_list", [])
            )
            if actual:
                modes = actual
        except Error:
            pass
        rng = next((x for x in z.get("range_step", []) if x.get("id") == "volume"), {})
        meta = {
            "model": info["model_name"],
            "device_id": info.get("device_id"),
            "firmware": info.get("system_version"),
            "api_version": info.get("api_version"),
            "room": room or info["model_name"],
            "inputs": ids(z.get("input_list", [])),
            "labels": labels,
            "modes": modes,
            "functions": z.get("func_list", []),
            "volume_range": rng,
            "link_server": "main"
            in f.get("distribution", {}).get("server_zone_list", []),
        }
        return meta

    def add(self, ip: str, *, from_discovery: bool = False) -> str | None:
        ip = local_ip(ip)
        m = self.probe(ip)
        old_id = m.get("device_id")
        if from_discovery and (
            old_id in self.cfg.get("forgotten_device_ids", [])
            or ip in self.cfg.get("forgotten_addresses", [])
        ):
            return None
        if old_id:
            for prev, record in list(self.cfg["devices"].items()):
                if prev != ip and record.get("device_id") == old_id:
                    # A rediscovered identity keeps its saved card position.
                    self.cfg["devices"] = {
                        (ip if key == prev else key): value
                        for key, value in self.cfg["devices"].items()
                        if key != ip
                    }
                    self.meta.pop(prev, None)
                    for key in ("main", "satellite"):
                        if self.cfg[key] == prev:
                            self.cfg[key] = ip
        if ip not in self.cfg["devices"]:
            # New installations read the same explicit main-zone name as iOS.
            # Known devices keep cached names until an explicit name refresh.
            try:
                current = self.api(ip, "system/getNameText", {"id": "main"})
                if (
                    current.get("id") == "main"
                    and isinstance(current.get("text"), str)
                    and current["text"].strip()
                ):
                    m["room"] = current["text"]
            except Error:
                pass  # Older firmware may only expose the aggregate name list.
            self.cfg["devices"][ip] = {"name": m["room"]}
        self.cfg["devices"][ip]["device_id"] = old_id
        self.meta[ip] = m
        if not from_discovery:
            # Only an explicit Add may restore an excluded physical identity.
            if old_id in self.cfg.get("forgotten_device_ids", []):
                self.cfg["forgotten_device_ids"] = [
                    identity
                    for identity in self.cfg.get("forgotten_device_ids", [])
                    if identity != old_id
                ]
            if ip in self.cfg.get("forgotten_addresses", []):
                self.cfg["forgotten_addresses"] = [
                    address
                    for address in self.cfg.get("forgotten_addresses", [])
                    if address != ip
                ]
        self.save()
        return ip

    def forget(self, ip: str, observed: object = None) -> str:
        """Local configuration only. No wake, unlink, or other player request."""
        self.known(ip)
        identity = self.cfg["devices"][ip].get("device_id")
        if observed is not None and observed != identity:
            raise Error("Apparaat-ID gewijzigd; zoek apparaten opnieuw.")
        previous = deepcopy(self.cfg)
        self.cfg["devices"].pop(ip)
        if identity:
            excluded = self.cfg.setdefault("forgotten_device_ids", [])
            if identity not in excluded:
                excluded.append(identity)
            # Retain saved preset name/icon and other room volumes. If the
            # leader is gone, never silently select a replacement source.
            for preset in self.cfg.get("presets", []):
                rooms = preset["rooms"]
                leader_removed = bool(rooms and rooms[0]["device_id"] == identity)
                preset["rooms"] = [
                    room for room in rooms if room["device_id"] != identity
                ]
                if leader_removed and preset["rooms"]:
                    preset["rooms"][0]["source"] = ""
            self.cfg.get("speaker_names", {}).pop(identity, None)
        else:
            # An old/offline record without a verified ID can only be excluded
            # by its saved address until the user explicitly adds it again.
            addresses = self.cfg.setdefault("forgotten_addresses", [])
            if ip not in addresses:
                addresses.append(ip)
        for key in ("main", "satellite"):
            if self.cfg[key] == ip:
                self.cfg[key] = ""
        self.cfg.pop("standby_selection", None)
        try:
            self.save()
        except OSError:
            self.cfg = previous
            raise Error("Apparaat kon niet worden vergeten.") from None
        self.meta.pop(ip, None)
        self.volume_step_times.pop(identity or ip, None)
        return "Apparaat uit overzicht verwijderd (niet uit MusicCast)."

    def status(self, ip: str) -> JsonObject:
        out: JsonObject = {
            "ip": ip,
            "name": self.cfg["devices"][ip].get("name", ip),
            "online": False,
        }
        try:
            if ip not in self.meta:
                self.meta[ip] = self.probe(ip)
            out.update(self.meta[ip])
            s = self.api(ip, "main/getStatus")
            out.update(status=s, online=True)
            try:
                d = self.api(ip, "dist/getDistributionInfo")
                if d.get("group_id") in ("", ZERO, None):
                    d["role"] = "none"
                elif d.get("role") == "none" and any(x != ip for x in clients(d)):
                    d["role"] = "server"
                out["dist"] = d
            except Error as e:
                out["link_error"] = str(e)
        except Error as e:
            out["error"] = str(e)
        return out

    def snapshot(self, ip: str) -> JsonObject:
        d = self.status(ip)
        speaker_snapshot(self, d)
        return d

    def state(self) -> JsonObject:
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            devices = list(pool.map(self.snapshot, list(self.cfg["devices"])))
        changed = False
        for d in devices:
            record = self.cfg["devices"][d["ip"]]
            identity = d.get("device_id")
            if not record.get("device_id") and isinstance(identity, str) and identity:
                record["device_id"] = identity
                changed = True
        if changed:
            self.save()
        return {
            "devices": devices,
            "presets": self.cfg.get("presets", []),
            "show_vinyl": self.cfg.get("show_vinyl", bool(self.cfg["main"])),
            "vinyl_art": art_revision(self.cfg),
            "main": self.cfg["main"],
            "satellite": self.cfg["satellite"],
            "demo": self.demo,
        }

    def known(self, ip: str) -> str:
        if ip not in self.cfg["devices"]:
            raise Error("Selecteer eerst een bekend apparaat.")
        return ip

    def ready(self, ip: str) -> JsonObject:
        d = self.status(self.known(ip))
        if not d["online"]:
            raise Error(f"{d['name']} is niet bereikbaar.")
        return d

    def setting(self, ip: str, kind: str, value: object) -> None:
        if kind == "volume":
            self.known(ip)
            if ip not in self.meta:
                self.meta[ip] = self.probe(ip)
            d = self.meta[ip]
            s = self.api(ip, "main/getStatus")
        else:
            d = self.ready(ip)
            s = d["status"]
        if kind == "power":
            if not isinstance(value, str) or value not in ("on", "standby"):
                raise Error("Ongeldige stroomstatus.")
            self.api(ip, "main/setPower", {"power": value})
        elif kind == "volume":
            r = d["volume_range"]
            lo = r.get("min")
            hi = r.get("max")
            step = r.get("step", 1)
            if (
                not isinstance(lo, (int, float))
                or not isinstance(hi, (int, float))
                or not isinstance(value, (int, float))
                or not step > 0
            ):
                raise Error("Volumebereik onbekend.")
            hi = min(hi, s.get("max_volume", hi))
            val = lo + round((max(lo, min(hi, value)) - lo) / step) * step
            if val > hi:
                val -= step
            self.api(ip, "main/setVolume", {"volume": val})
        elif kind == "mute":
            if not isinstance(value, bool):
                raise Error("Ongeldige mute-waarde.")
            self.api(ip, "main/setMute", {"enable": str(value).lower()})
        elif kind == "source":
            if (
                not isinstance(value, str)
                or value not in d["inputs"]
                or value == "mc_link"
            ):
                raise Error("Bron niet beschikbaar.")
            if s["power"] != "on":
                self.api(ip, "main/setPower", {"power": "on"})
                time.sleep(0.8)
            self.api(ip, "main/setInput", {"input": value})
        elif kind == "mode":
            if not isinstance(value, str) or value not in d["modes"]:
                raise Error("Sound Field niet beschikbaar.")
            self.api(ip, "main/setSoundProgram", {"program": value})
        else:
            raise Error("Onbekende bediening.")

    def topology(self) -> Topology:
        result = {}
        for ip in self.cfg["devices"]:
            d = self.ready(ip)
            if "dist" not in d:
                raise Error(f"{ip}: Link-status niet beschikbaar.")
            result[ip] = d["dist"]
        return result

    def _try_probe(self, ip: str) -> tuple[str, JsonObject | None]:
        try:
            return ip, self.probe(ip)
        except Exception:
            return ip, None
