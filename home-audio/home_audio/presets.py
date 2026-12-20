from .devices import clients
from .groups import GroupController
from .room_names import preset_rooms, remember_preset_devices
from .types import Error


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
    remember_preset_devices(controller)
    rooms = preset_rooms(controller)

    def room(role: str) -> str:
        if role not in rooms:
            raise Error("Ruimte niet uniek gevonden: " + role)
        ip = rooms[role]
        identity = controller.api(ip, "system/getDeviceInfo").get("device_id")
        if identity != controller.cfg.get("preset_devices", {}).get(role):
            raise Error("Apparaat-ID gewijzigd; zoek apparaten opnieuw: " + role)
        return ip

    if preset == "morning":
        ip = room("De Zwarte")

        if "spotify" not in controller.ready(ip)["inputs"]:
            raise Error(
                "Spotify niet beschikbaar op " + controller.cfg["devices"][ip]["name"]
            )

        top = controller.topology()
        controller.detach(list(top), top)

        d = controller.ready(ip)
        if d["status"]["input"] != "spotify" or d["status"]["power"] != "on":
            controller.setting(ip, "source", "spotify")

        _standby_others(controller, {ip})

        return "Morning Mood: Spotify op " + controller.cfg["devices"][ip]["name"] + "."

    if preset not in ("daily_spots", "daily_net"):
        raise Error("Onbekende luisterpreset.")

    leader = room("LP hoek")
    peers = [room("Eethoek"), room("De Grieze")]
    src = "spotify" if preset == "daily_spots" else "net_radio"

    if src not in controller.ready(leader)["inputs"]:
        raise Error("Gewenste bron is niet beschikbaar.")

    top = controller.topology()
    master = top[leader]
    selected = {leader, *peers}
    others = [ip for ip in top if ip not in selected]

    already_linked = (
        master.get("role") == "server"
        and set(clients(master)) == set(peers)
        and all(
            top[x].get("role") == "client"
            and top[x].get("group_id") == master.get("group_id")
            and controller.ready(x)["status"]["power"] == "on"
            for x in peers
        )
        and all(
            top[x].get("role") == "none"
            or top[x].get("group_id") != master.get("group_id")
            for x in others
        )
    )

    # Remove unrelated groups too. Preserve an exact existing daily group
    # rather than interrupt its playback just to switch between daily sources.
    controller.detach(others if already_linked else list(top), top)

    current = controller.ready(leader)["status"]

    if current["input"] != src or current["power"] != "on":
        controller.setting(leader, "source", src)

    if not already_linked:
        controller.group(leader, peers)

    _standby_others(controller, selected)

    label = "Daily Spots" if preset == "daily_spots" else "Daily Net"
    return (
        label
        + ": "
        + ", ".join(controller.cfg["devices"][ip]["name"] for ip in [leader, *peers])
        + "."
    )
