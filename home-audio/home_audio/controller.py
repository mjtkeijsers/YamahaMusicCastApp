import concurrent.futures
from copy import deepcopy
from typing import cast

from .dashboard_groups import activate_group_shortcut, group_shortcuts
from .demo import Demo
from .groups import GroupController
from .media import playback, radio_action
from .player_power import change_mute, change_power, context
from .preset_config import delete_preset, save_preset
from .presets import activate_preset, vinyl
from .recovery import dashboard_observation, verified_house
from .room_names import import_names, save_settings, settings_context
from .sources import select_leader_input, source_menus
from .speakers import switch_speaker
from .standby import (
    dashboard_available,
    dashboard_context,
    dashboard_power,
    remember_player_off,
)
from .transport import discover
from .types import Error, JsonObject, Preset
from .volume_steps import legacy_volume_step


class Controller(GroupController):
    last_activated_preset: Preset | None = None

    def state(self) -> JsonObject:
        state = super().state()
        state["settings_context"] = settings_context(self)
        state["power_context"] = context(state["devices"])
        observation = dashboard_observation(self, state["devices"])
        state["dashboard_context"] = dashboard_context(self, observation)
        state["dashboard_recovery_required"] = (
            observation is not None
            and verified_house({d["ip"]: d for d in state["devices"]}) is None
        )
        state["dashboard_power_available"] = dashboard_available(self, state["devices"])
        state["source_menus"] = source_menus(self, state["devices"])
        state["group_shortcuts"] = group_shortcuts(self, state["devices"])
        return state

    def vinyl(self) -> str:
        result = vinyl(self)
        self.last_activated_preset = None
        return result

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
            result = activate_preset(self, b["id"])
            self.last_activated_preset = deepcopy(
                next(p for p in self.cfg.get("presets", []) if p["id"] == b["id"])
            )
            return result

        if action in ("radio_select", "radio_save", "radio_move", "radio_remove"):
            return radio_action(self, action, b)

        if action == "speaker":
            return switch_speaker(self, b)
        if action == "dashboard_power":
            result = dashboard_power(
                self, b.get("dashboard_context"), self.last_activated_preset
            )
            if result == "Luisterselectie hervat.":
                selection = self.cfg.get("standby_selection", {})
                self.last_activated_preset = (
                    deepcopy(cast(Preset, selection["preset"]))
                    if selection.get("kind") == "preset"
                    else None
                )
            elif not self.cfg.get("standby_selection"):
                self.last_activated_preset = None
            return result
        if action == "device":
            if b["kind"] == "mute":
                return change_mute(self, b["ip"], b["value"], b.get("device_id"))
            if b["kind"] == "source":
                return select_leader_input(
                    self,
                    b["ip"],
                    b["value"],
                    b.get("power_context"),
                    b.get("menu", "player"),
                )
            if b["kind"] == "power":
                return change_power(
                    self,
                    b["ip"],
                    b["value"],
                    b.get("power_context"),
                    lambda house, ip: remember_player_off(
                        self, house, ip, self.last_activated_preset
                    ),
                )
            if b["kind"] == "volume":
                legacy_volume_step(self, b["ip"], b["value"])
                return "Opdracht verzonden."
            self.setting(b["ip"], b["kind"], b["value"])
            return "Opdracht verzonden."
        if action == "group":
            return self.group(b["leader"], b["peers"])
        if action in ("whole", "resync"):
            result = activate_group_shortcut(
                self, action, b.get("power_context"), b.get("leader"), b.get("source")
            )
            if action == "whole":
                self.last_activated_preset = None
            return result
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
