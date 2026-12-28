from .groups import GroupController
from .player_power import _write
from .sources import media_context
from .types import Error, JsonObject


def playback(controller: GroupController, b: JsonObject) -> str:
    ip = controller.known(b["ip"])
    command = b["command"]
    bits = {"play": 1, "pause": 4, "previous": 8, "next": 16}

    if command not in bits:
        raise Error("Ongeldige afspeelopdracht.")

    observed = media_context(controller, ip, b.get("power_context"))
    status = controller.api(ip, "main/getStatus")
    info = controller.api(ip, "netusb/getPlayInfo")

    if (
        status.get("power") != "on"
        or status.get("input") != info.get("input")
        or status.get("input")
        not in ("spotify", "net_radio", "server", "usb", "airplay", "bluetooth")
    ):
        raise Error("Geen geschikte afspeelbron.")

    if not (info.get("attribute", 0) & bits[command]):
        raise Error("Deze afspeelopdracht wordt niet ondersteund.")

    media_context(controller, ip, observed)
    _write(controller, ip, "netusb/setPlayback", {"playback": command})
    return "Afspeelopdracht verzonden."


def _preset_slots(controller: GroupController, ip: str) -> list[list[str]]:
    """Compare slot contents, ignoring artwork that may change independently."""
    entries = controller.api(ip, "netusb/getPresetInfo").get("preset_info")
    if not isinstance(entries, list):
        raise Error("Ongeldige favorietenlijst.")
    result: list[list[str]] = []
    for item in entries:
        if not isinstance(item, dict) or not isinstance(item.get("input"), str):
            raise Error("Ongeldige favorietenlijst.")
        text = item.get("text")
        if text is not None and not isinstance(text, str):
            raise Error("Ongeldige favorietenlijst.")
        result.append([item["input"], text or ""])
    return result


def edit_favourite(
    controller: GroupController, ip: str, action: str, b: JsonObject, observed: str
) -> str:
    """One receiver command; protect every non-radio slot and verify readback."""
    expected_id = controller.cfg["devices"][ip].get("device_id")
    if (
        not expected_id
        or controller.api(ip, "system/getDeviceInfo").get("device_id") != expected_id
    ):
        raise Error("Apparaat-ID gewijzigd; zoek apparaten opnieuw.")
    slots = _preset_slots(controller, ip)
    if b.get("snapshot") != slots:
        raise Error("Favorieten gewijzigd. Vernieuw de lijst.")

    def index(value: object) -> int:
        if (
            type(value) is not int
            or not 1 <= value <= len(slots)
            or slots[value - 1][0] != "net_radio"
            or not slots[value - 1][1]
        ):
            raise Error("Ongeldige favoriet.")
        return value - 1

    source = index(b.get("from"))
    expected = slots.copy()
    if action == "radio_remove":
        expected[source] = ["unknown", ""]
        media_context(controller, ip, observed)
        if _preset_slots(controller, ip) != slots:
            raise Error("Favorieten gewijzigd. Vernieuw de lijst.")
        _write(controller, ip, "netusb/clearPreset", {"num": source + 1})
    else:
        target = index(b.get("to"))
        if source == target:
            raise Error("Ongeldige favoriet.")
        affected = slots[min(source, target) : max(source, target) + 1]
        if any(s[0] != "net_radio" and s != ["unknown", ""] for s in affected):
            raise Error("Verplaatsen kan geen andere Yamaha-presets passeren.")
        expected.insert(target, expected.pop(source))
        media_context(controller, ip, observed)
        if _preset_slots(controller, ip) != slots:
            raise Error("Favorieten gewijzigd. Vernieuw de lijst.")
        _write(
            controller, ip, "netusb/movePreset", {"from": source + 1, "to": target + 1}
        )
    if _preset_slots(controller, ip) != expected:
        raise Error("Wijziging van favorieten niet bevestigd. Vernieuw de lijst.")
    return "Favorieten bijgewerkt."


def radio_action(controller: GroupController, action: str, b: JsonObject) -> str:
    ip = controller.known(b["ip"])
    status = controller.api(ip, "main/getStatus")

    if status.get("power") != "on" or status.get("input") != "net_radio":
        raise Error("Selecteer eerst Net Radio.")

    observed = media_context(controller, ip, b.get("power_context"))
    if action in ("radio_move", "radio_remove"):
        return edit_favourite(controller, ip, action, b, observed)

    if action == "radio_select":
        kind = b.get("kind")
        name = b.get("name")

        if kind == "recent":
            items = controller.api(ip, "netusb/getRecentInfo").get("recent_info", [])
            command = "netusb/recallRecentItem"
        elif kind == "preset":
            items = controller.api(ip, "netusb/getPresetInfo").get("preset_info", [])
            command = "netusb/recallPreset"
        else:
            raise Error("Onbekend stationstype.")

        matches = [
            i + 1
            for i, x in enumerate(items)
            if x.get("input") == "net_radio" and x.get("text") == name
        ]

        if len(matches) != 1:
            raise Error("Station niet uniek gevonden. Vernieuw de lijst.")

        media_context(controller, ip, observed)
        _write(controller, ip, command, {"zone": "main", "num": matches[0]})

        return "Station geselecteerd."

    info = controller.api(ip, "netusb/getPlayInfo")
    if (
        info.get("input") != "net_radio"
        or info.get("playback") != "play"
        or not info.get("artist")
    ):
        raise Error("Start eerst een radiostation.")

    presets = controller.api(ip, "netusb/getPresetInfo").get("preset_info", [])

    name = info["artist"].strip()

    def station_key(text: str) -> str:
        return text.split(" (")[0].strip().casefold()

    if any(
        x.get("input") == "net_radio"
        and station_key(x.get("text", "")) == station_key(name)
        for x in presets
    ):
        return "Dit station is al opgeslagen."

    # The favourites grid and write limit refer to radio entries, not
    # other Yamaha preset types or the physical slot number.
    if sum(1 for x in presets if x.get("input") == "net_radio" and x.get("text")) >= 8:
        raise Error("Maximaal 8 radiofavorieten; verwijder eerst een oude.")

    free = next(
        (
            i + 1
            for i, x in enumerate(presets)
            if x.get("input") == "unknown" and not x.get("text")
        ),
        None,
    )

    if free is None:
        raise Error("Geen vrije Yamaha-preset beschikbaar.")

    media_context(controller, ip, observed)
    # The Yamaha preset slots are shared with other controllers. Confirm the
    # chosen slot is still empty and the playing station is unchanged.
    latest = _preset_slots(controller, ip)
    if latest != [[p.get("input"), p.get("text") or ""] for p in presets]:
        raise Error("Favorieten gewijzigd. Vernieuw de lijst.")
    now = controller.api(ip, "netusb/getPlayInfo")
    if (
        now.get("input") != "net_radio"
        or now.get("playback") != "play"
        or station_key(str(now.get("artist", ""))) != station_key(name)
    ):
        raise Error("Radiolijst gewijzigd. Zoek opnieuw.")
    _write(controller, ip, "netusb/storePreset", {"num": free})
    return "Opslaan aangevraagd in preset " + str(free) + "."
