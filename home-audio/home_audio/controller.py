import concurrent.futures
from typing import cast

from .demo import Demo
from .groups import GroupController
from .media import playback, radio_action
from .preset_config import delete_preset, save_preset
from .presets import activate_preset, listening_preset, vinyl
from .room_names import import_names, save_settings
from .speakers import switch_speaker
from .transport import discover
from .types import Error, JsonObject


class Controller(GroupController):
    def vinyl(self) -> str:
        return vinyl(self)

    def listening_preset(self, preset: str) -> str:
        return listening_preset(self, preset)

    def dispatch(self, b: JsonObject) -> str:
        action = b.get("action")
        if action == "discover":
            ips = list(cast(Demo, self.api).devices) if self.demo else discover()
            with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
                results = list(pool.map(self._try_probe, ips))
            for ip, m in results:
                if m:
                    self.add(ip)
            return (
                f"{sum(m is not None for _, m in results)} Yamaha-apparaten gevonden."
            )
        if action == "add":
            self.add(b["ip"])
            return "Apparaat toegevoegd."
        if action == "settings":
            return save_settings(self, b)
        if action == "import_names":
            return import_names(self)
        if action == "forget":
            ip = self.known(b["ip"])
            self.cfg["devices"].pop(ip)
            self.meta.pop(ip, None)
            for k in ("main", "satellite"):
                if self.cfg[k] == ip:
                    self.cfg[k] = ""
            self.save()
            return "Apparaat uit overzicht verwijderd (niet uit MusicCast)."

        if action == "playback":
            return playback(self, b)
        if action == "quicklink":
            return self.quick_link(b["leader"], b["peer"], b.get("remove", False))
        if action == "save_preset":
            return save_preset(self, b.get("preset"))
        if action == "delete_preset":
            return delete_preset(self, b.get("id"))
        if action == "activate_preset":
            return activate_preset(self, b["id"])
        if action == "listening_preset":
            return self.listening_preset(b["preset"])

        if action in ("radio_select", "radio_save"):
            return radio_action(self, action, b)

        if action == "speaker":
            return switch_speaker(self, b)
        if action == "device":
            self.setting(b["ip"], b["kind"], b["value"])
            return "Opdracht verzonden."
        if action == "group":
            return self.group(b["leader"], b["peers"])
        if action == "whole":
            leader = self.known(b["leader"])
            return self.group(
                leader,
                [ip for ip in self.cfg["devices"] if ip != leader],
                name="Hele huis",
            )
        if action == "resync":
            return self.resync(b["leader"], b["peers"])
        if action == "unlink":
            self.detach([self.known(x) for x in b["ips"]], self.topology())
            return "Betrokken groepen ontkoppeld."
        if action == "vinyl":
            return self.vinyl()
        if action == "alloff":
            errors = []
            for ip in self.cfg["devices"]:
                try:
                    self.setting(ip, "power", "standby")
                except Error as e:
                    errors.append(str(e))
            if errors:
                raise Error("Niet alle apparaten uitgeschakeld: " + "; ".join(errors))
            return "Alle apparaten in standby."
        if action == "groupvol":
            for ip in dict.fromkeys(b["ips"]):
                d = self.ready(ip)
                r = d["volume_range"]
                s = d["status"]
                if s["power"] == "on" and "min" in r and "max" in r:
                    self.setting(
                        ip,
                        "volume",
                        s["volume"]
                        + (r["max"] - r["min"])
                        * max(-0.05, min(0.05, float(b["delta"]))),
                    )
            return "Relatief groepsvolume aangepast."
        raise Error("Onbekende actie.")
