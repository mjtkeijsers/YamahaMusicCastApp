from .devices import DeviceController
from .types import Error, JsonObject


def playback(controller: DeviceController, b: JsonObject) -> str:
    ip = controller.known(b["ip"])
    command = b["command"]
    bits = {"play": 1, "pause": 4, "previous": 8, "next": 16}

    if command not in bits:
        raise Error("Ongeldige afspeelopdracht.")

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

    controller.api(ip, "netusb/setPlayback", {"playback": command})
    return "Afspeelopdracht verzonden."


def radio_action(controller: DeviceController, action: str, b: JsonObject) -> str:
    ip = controller.known(b["ip"])
    status = controller.api(ip, "main/getStatus")

    if status.get("power") != "on" or status.get("input") != "net_radio":
        raise Error("Selecteer eerst Net Radio.")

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

        controller.api(ip, command, {"zone": "main", "num": matches[0]})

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

    controller.api(ip, "netusb/storePreset", {"num": free})
    return "Opslaan aangevraagd in preset " + str(free) + "."
