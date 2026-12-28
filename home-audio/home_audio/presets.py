"""Explicit exclusive listening presets and the optional RCA Vinyl pair."""

from .groups import GroupController
from .listening import ListeningPlan, activate_listening
from .player_power import _house, _range
from .preset_config import resolve, selectable_source, source_for
from .types import Error


def vinyl(controller: GroupController) -> str:
    a, b = controller.cfg["main"], controller.cfg["satellite"]
    if not a or a == b:
        raise Error("Wijs eerst Main toe bij Instellingen.")
    house = _house(controller, refresh_features=True)
    rooms: list[tuple[str, str, float | None]] = [(a, "phono", None)]
    if b:
        rooms.append((b, source_for("cd", house.devices[b]), None))
    for ip, src, _ in rooms:
        if src not in house.devices[ip]["inputs"]:
            raise Error(f"{ip}: {src.upper()} ontbreekt.")
    activate_listening(controller, house, ListeningPlan(rooms, False, None))
    if b:
        return "Vinyl: Main PHONO, Satellite CD via RCA. Overige ruimtes in standby."
    return "Vinyl: Main PHONO. Overige ruimtes in standby."


def activate_preset(controller: GroupController, slot: str) -> str:
    preset = next(
        (p for p in controller.cfg.get("presets", []) if p["id"] == slot), None
    )
    if preset is None:
        raise Error("Onbekende preset.")
    linked = len(preset["rooms"]) > 1
    ips = [resolve(controller, room["device_id"]) for room in preset["rooms"]]
    if len(set(ips)) != len(ips):
        raise Error("Ongeldige preset.")
    house = _house(controller, refresh_features=True)
    rooms: list[tuple[str, str, float | None]] = []
    for index, (ip, room) in enumerate(zip(ips, preset["rooms"], strict=True)):
        d = house.devices[ip]
        src = source_for(room["source"], d) if index == 0 else ""
        if index == 0 and (not selectable_source(src) or src not in d["inputs"]):
            raise Error("Bron niet beschikbaar: " + d["name"])
        if linked and index == 0 and not d["link_server"]:
            raise Error("Dit apparaat kan geen groepsleider zijn.")
        if linked and index > 0 and "mc_link" not in d["inputs"]:
            raise Error("Bron niet beschikbaar: " + d["name"])
        volume = room.get("volume")
        if volume is not None:
            try:
                _range(d, standby=not house.powered(ip))
            except Error:
                raise Error("Volumebereik onbekend: " + d["name"]) from None
        rooms.append((ip, src, volume))
    activate_listening(controller, house, ListeningPlan(rooms, linked, preset["name"]))
    return preset["name"] + " geactiveerd."
