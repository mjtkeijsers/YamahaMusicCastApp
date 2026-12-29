"""Explicit exclusive listening presets and the optional RCA Vinyl pair."""

from .groups import GroupController
from .listening import ListeningPlan, activate_listening
from .player_power import House, _range, _read_house
from .preset_config import resolve, selectable_source, source_for
from .recovery import recover_standby, verified_house
from .types import Error, JsonObject


def _activation_house(
    controller: GroupController,
    devices: dict[str, JsonObject],
    house: House | None,
    rooms: list[tuple[str, str, float | None]],
) -> House:
    if house is not None:
        return house
    # Validate selected players can be woken again before disrupting playback.
    if any("power" not in devices[ip]["functions"] for ip, _, _ in rooms):
        raise Error("Stroomregeling niet beschikbaar.")
    return recover_standby(controller, devices)


def vinyl(controller: GroupController) -> str:
    a, b = controller.cfg["main"], controller.cfg["satellite"]
    if not a or a == b:
        raise Error("Wijs eerst Main toe bij Instellingen.")
    devices = _read_house(controller, refresh_features=True)
    house = verified_house(devices)
    rooms: list[tuple[str, str, float | None]] = [(a, "phono", None)]
    if b:
        rooms.append((b, source_for("cd", devices[b]), None))
    for ip, src, _ in rooms:
        if src not in devices[ip]["inputs"]:
            raise Error(f"{ip}: {src.upper()} ontbreekt.")
    house = _activation_house(controller, devices, house, rooms)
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
    if not preset["rooms"] or not preset["rooms"][0]["source"]:
        raise Error("Configureer deze preset opnieuw.")
    linked = len(preset["rooms"]) > 1
    ips = [resolve(controller, room["device_id"]) for room in preset["rooms"]]
    if len(set(ips)) != len(ips):
        raise Error("Ongeldige preset.")
    devices = _read_house(controller, refresh_features=True)
    house = verified_house(devices)
    rooms: list[tuple[str, str, float | None]] = []
    for index, (ip, room) in enumerate(zip(ips, preset["rooms"], strict=True)):
        d = devices[ip]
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
                _range(d, standby=house is None or not house.powered(ip))
            except Error:
                raise Error("Volumebereik onbekend: " + d["name"]) from None
        rooms.append((ip, src, volume))
    house = _activation_house(controller, devices, house, rooms)
    activate_listening(controller, house, ListeningPlan(rooms, linked, preset["name"]))
    return preset["name"] + " geactiveerd."
