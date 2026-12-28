import time

from .devices import clients
from .groups import GroupController
from .preset_config import resolve, selectable_source, source_for
from .types import Error, JsonObject


def _confirm_status(controller: GroupController, ip: str, **expected: str) -> None:
    """Poll reads only; never retry a power or input write."""
    for attempt in range(5):
        status = controller.ready(ip)["status"]
        if all(status.get(key) == value for key, value in expected.items()):
            return
        if attempt < 4:
            time.sleep(0.3)
    raise Error("Opdracht niet bevestigd: " + controller.cfg["devices"][ip]["name"])


def _preflight_household(controller: GroupController, selected: set[str]) -> None:
    """Check all identities and power capabilities before exclusive mutations."""
    for ip, record in controller.cfg["devices"].items():
        d = controller.ready(ip)
        identity = record.get("device_id") or d.get("device_id")
        if (
            not identity
            or controller.api(ip, "system/getDeviceInfo").get("device_id") != identity
        ):
            raise Error("Apparaat-ID gewijzigd; zoek apparaten opnieuw.")
        desired = "on" if ip in selected else "standby"
        if d["status"].get("power") != desired and "power" not in d["functions"]:
            raise Error("Stroomregeling niet beschikbaar: " + d["name"])


def _prepare_room(
    controller: GroupController, ip: str, source: str, volume: float | None = None
) -> None:
    if controller.ready(ip)["status"]["power"] != "on":
        controller.setting(ip, "power", "on")
        _confirm_status(controller, ip, power="on")
    if volume is not None:
        controller.setting(ip, "volume", volume)
    if source and controller.ready(ip)["status"]["input"] != source:
        controller.setting(ip, "source", source)
        _confirm_status(controller, ip, power="on", input=source)


def vinyl(controller: GroupController) -> str:
    a, b = controller.cfg["main"], controller.cfg["satellite"]
    if not a or a == b:
        raise Error("Wijs eerst Main toe bij Instellingen.")
    rooms = [(a, "phono")]
    if b:
        rooms.append((b, source_for("cd", controller.ready(b))))
    for ip, src in rooms:
        if src not in controller.ready(ip)["inputs"]:
            raise Error(f"{ip}: {src.upper()} ontbreekt.")
    selected = {ip for ip, _ in rooms}
    _preflight_household(controller, selected)
    top = controller.topology()
    controller.detach(list(top), top)
    _standby_others(controller, selected)
    for ip, src in rooms:
        _prepare_room(controller, ip, src)
    if b:
        return "Vinyl: Main PHONO, Satellite CD via RCA. Overige ruimtes in standby."
    return "Vinyl: Main PHONO. Overige ruimtes in standby."


def _standby_others(controller: GroupController, selected: set[str]) -> None:
    """Stop unused rooms, attempting every one; abort playback if any fails."""
    errors = []
    for ip in controller.cfg["devices"]:
        if ip in selected:
            continue
        try:
            if controller.ready(ip)["status"]["power"] != "standby":
                controller.setting(ip, "power", "standby")
            _confirm_status(controller, ip, power="standby")
        except Error as exc:
            name = controller.cfg["devices"][ip]["name"]
            errors.append(f"{name}: {exc}")
    if errors:
        raise Error("Niet alle overige ruimtes in standby: " + "; ".join(errors))


def activate_preset(controller: GroupController, slot: str) -> str:
    preset = next(
        (p for p in controller.cfg.get("presets", []) if p["id"] == slot), None
    )
    if preset is None:
        raise Error("Onbekende preset.")
    linked = len(preset["rooms"]) > 1
    prepared: list[tuple[str, JsonObject, str, float | None]] = []
    for index, room in enumerate(preset["rooms"]):
        ip = resolve(controller, room["device_id"])
        d = controller.ready(ip)
        src = source_for(room["source"], d) if index == 0 else ""
        if index == 0 and (not selectable_source(src) or src not in d["inputs"]):
            raise Error("Bron niet beschikbaar: " + d["name"])
        if linked and index == 0 and not d["link_server"]:
            raise Error("Dit apparaat kan geen groepsleider zijn.")
        volume = room.get("volume")
        if volume is not None:
            rng = d["volume_range"]
            if (
                "min" not in rng
                or "max" not in rng
                or "volume" not in d["functions"]
                or d["status"].get("volume") is None
            ):
                raise Error("Volumebereik onbekend: " + d["name"])
            volume = rng["min"] + (rng["max"] - rng["min"]) * volume / 100
        prepared.append((ip, d, src, volume))

    leader = prepared[0][0]
    selected = {ip for ip, _, _, _ in prepared}
    _preflight_household(controller, selected)
    top = controller.topology()
    peers = [ip for ip, _, _, _ in prepared[1:]]
    others = [ip for ip in top if ip not in selected]
    master = top[leader]
    already_linked = linked and (
        master.get("role") == "server"
        and set(clients(master)) == set(peers)
        and all(d["status"]["power"] == "on" for _, d, _, _ in prepared)
        and all(
            top[ip].get("role") == "client"
            and top[ip].get("group_id") == master.get("group_id")
            for ip in peers
        )
        and all(
            top[ip].get("role") == "none"
            or top[ip].get("group_id") != master.get("group_id")
            for ip in others
        )
    )
    controller.detach(others if already_linked else list(top), top)
    _standby_others(controller, selected)
    for ip, _, src, volume in prepared:
        _prepare_room(controller, ip, src, volume)
    if linked:
        if already_linked:
            controller.name_group(leader, peers, preset["name"])
        else:
            controller.group(leader, peers, name=preset["name"])
    return preset["name"] + " geactiveerd."
