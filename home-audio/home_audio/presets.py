from .devices import clients
from .groups import GroupController
from .preset_config import SLOTS, migrate, resolve, source_for
from .room_names import remember_preset_devices
from .types import Error, JsonObject


def vinyl(controller: GroupController) -> str:
    a, b = controller.cfg["main"], controller.cfg["satellite"]
    if not a or not b or a == b:
        raise Error("Wijs eerst Main en Satellite toe bij Instellingen.")
    sat_inputs = controller.ready(b)["inputs"]
    cd_input = "line_cd" if "line_cd" in sat_inputs else "cd"
    for ip, src in [(a, "phono"), (b, cd_input)]:
        if src not in controller.ready(ip)["inputs"]:
            raise Error(f"{ip}: {src.upper()} ontbreekt.")
    controller.detach([a, b], controller.topology())
    controller.setting(a, "source", "phono")
    controller.setting(b, "source", cd_input)
    return "Vinyl: Main PHONO, Satellite CD. Geen MusicCast Link tussen deze apparaten."


def _standby_others(controller: GroupController, selected: set[str]) -> None:
    """Stop unused rooms, attempting every one even if a command fails."""
    errors = []
    for ip in controller.cfg["devices"]:
        if ip in selected:
            continue
        try:
            if controller.ready(ip)["status"]["power"] == "on":
                controller.setting(ip, "power", "standby")
        except Error as exc:
            name = controller.cfg["devices"][ip]["name"]
            errors.append(f"{name}: {exc}")
    if errors:
        raise Error("Niet alle overige ruimtes in standby: " + "; ".join(errors))


def listening_preset(controller: GroupController, preset: str) -> str:
    """Compatibility endpoint for older clients; use the same execution engine."""
    if preset not in SLOTS:
        raise Error("Onbekende luisterpreset.")
    if "presets" not in controller.cfg:
        remember_preset_devices(controller)
        migrate(controller)
    if not any(p["id"] == preset for p in controller.cfg.get("presets", [])):
        raise Error("Ruimte niet uniek gevonden of preset niet ingesteld.")
    return activate_preset(controller, preset)


def activate_preset(controller: GroupController, slot: str) -> str:
    preset = next(
        (p for p in controller.cfg.get("presets", []) if p["id"] == slot), None
    )
    if preset is None:
        raise Error("Onbekende preset.")
    linked = preset["mode"] == "linked"
    prepared: list[tuple[str, JsonObject, str, float | None]] = []
    for room in preset["rooms"]:
        ip = resolve(controller, room["device_id"])
        if (
            controller.api(ip, "system/getDeviceInfo").get("device_id")
            != room["device_id"]
        ):
            raise Error("Apparaat-ID gewijzigd; zoek apparaten opnieuw.")
        d = controller.ready(ip)
        src = source_for(room["source"], d)
        if (not linked or not prepared) and src not in d["inputs"]:
            raise Error("Bron niet beschikbaar: " + d["name"])
        if linked and not prepared and not d["link_server"]:
            raise Error("Dit apparaat kan geen groepsleider zijn.")
        volume = room.get("volume")
        if volume is not None:
            rng = d["volume_range"]
            if "min" not in rng or "max" not in rng:
                raise Error("Volumebereik onbekend: " + d["name"])
            volume = rng["min"] + (rng["max"] - rng["min"]) * volume / 100
        prepared.append((ip, d, src, volume))

    top = controller.topology()
    leader = prepared[0][0]
    selected = {ip for ip, _, _, _ in prepared}
    peers = [ip for ip, _, _, _ in prepared[1:]]
    others = [ip for ip in top if ip not in selected]
    master = top[leader]
    already_linked = linked and (
        master.get("role") == "server"
        and set(clients(master)) == set(peers)
        and all(
            top[ip].get("role") == "client"
            and top[ip].get("group_id") == master.get("group_id")
            and d["status"]["power"] == "on"
            for ip, d, _, _ in prepared[1:]
        )
        and all(
            top[ip].get("role") == "none"
            or top[ip].get("group_id") != master.get("group_id")
            for ip in others
        )
    )
    detach = (
        others
        if already_linked and preset["exclusive"]
        else (
            []
            if already_linked
            else list(top)
            if preset["exclusive"]
            else list(selected)
        )
    )
    controller.detach(detach, top)
    # Set explicit starting volumes before starting new sources or linking.
    for ip, _, _, volume in prepared:
        if volume is not None:
            controller.setting(ip, "volume", volume)
    for ip, _, src, _ in prepared[:1] if linked else prepared:
        current = controller.ready(ip)["status"]
        if current["input"] != src or current["power"] != "on":
            controller.setting(ip, "source", src)
    if linked:
        if already_linked:
            controller.name_group(leader, peers, preset["name"])
        else:
            controller.group(leader, peers, name=preset["name"])
    if preset["exclusive"]:
        _standby_others(controller, selected)
    return preset["name"] + " geactiveerd."
