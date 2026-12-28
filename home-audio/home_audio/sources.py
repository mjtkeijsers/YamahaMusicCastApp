"""Verified leader-only source selection and explicit Spotify readiness."""

import time

from .groups import GroupController
from .player_power import (
    House,
    _confirm_groups,
    _confirm_status,
    _house,
    _identity,
    _validate,
    _write,
    context,
)
from .preset_config import selectable_source
from .types import Error, JsonObject

PREFERRED = ("net_radio", "spotify")
LINKED_MEDIA = ("juke", "qobuz", "tidal", "deezer", "server", "bluetooth", "usb")


def choices(device: JsonObject, *, linked: bool, menu: str) -> list[str]:
    available = list(dict.fromkeys(i for i in device["inputs"] if selectable_source(i)))
    if menu == "now_playing":
        if device["status"].get("input") == "phono":
            return []
        if linked:
            return [i for i in (*PREFERRED, *LINKED_MEDIA) if i in available]
    return [i for i in PREFERRED if i in available] + [
        i for i in available if i not in PREFERRED
    ]


def source_menus(
    controller: GroupController, devices: list[JsonObject]
) -> JsonObject | None:
    """Expose the same eligibility used by the command, without touching hardware."""
    if context(devices) is None or any(
        not d.get("device_id")
        or d["device_id"] != controller.cfg["devices"][d["ip"]].get("device_id")
        or d["status"].get("power") not in ("on", "standby")
        for d in devices
    ):
        return None
    if len({d["device_id"] for d in devices}) != len(devices):
        return None
    try:
        house = _validate({d["ip"]: d for d in devices})
        leader = house.active_leader()
        if leader is None:
            return None
        device = house.devices[leader]
        linked = bool(house.groups.get(leader))
        return {
            "ip": leader,
            "player": choices(device, linked=linked, menu="player"),
            "now_playing": choices(device, linked=linked, menu="now_playing"),
        }
    except (Error, KeyError, TypeError, AttributeError):
        return None


def media_context(controller: GroupController, ip: str, observed: object = None) -> str:
    """Media commands may only target the one freshly verified active leader."""
    controller.known(ip)
    house = _house(controller)
    current = context(list(house.devices.values()))
    if current is None or (observed is not None and observed != current):
        raise Error("Spelerstatus gewijzigd; probeer opnieuw.")
    if house.active_leader() != ip:
        raise Error("Alleen de actieve groepsleider kan een bron kiezen.")
    return current


def _same_listening(controller: GroupController, expected: House) -> House:
    current = _confirm_groups(
        controller,
        expected.groups,
        {ip: expected.group_id(ip) for ip in expected.devices},
    )
    if context(list(current.devices.values())) != context(
        list(expected.devices.values())
    ):
        raise Error("Spelerstatus gewijzigd; probeer opnieuw.")
    return current


def _spotify_info(controller: GroupController, ip: str) -> JsonObject:
    _identity(controller, ip)
    status = controller.api(ip, "main/getStatus")
    if status.get("power") != "on" or status.get("input") != "spotify":
        raise Error("Spelerstatus gewijzigd; probeer opnieuw.")
    return controller.api(ip, "netusb/getPlayInfo")


def _supports_play(info: JsonObject) -> bool:
    attribute = info.get("attribute")
    return type(attribute) is int and bool(attribute & 1)


def start_spotify(controller: GroupController, house: House, ip: str) -> None:
    """Only invoked by explicit source/preset/resume commands, never by polling."""
    if (
        house.active_leader() != ip
        or house.devices[ip]["status"].get("input") != "spotify"
    ):
        raise Error("Spelerstatus gewijzigd; probeer opnieuw.")
    # Initial input confirmation has succeeded. A later input change is external.
    for attempt in range(20):
        _identity(controller, ip)
        status = controller.api(ip, "main/getStatus")
        if status.get("power") != "on" or status.get("input") != "spotify":
            raise Error("Spelerstatus gewijzigd; probeer opnieuw.")
        try:
            info = controller.api(ip, "netusb/getPlayInfo")
        except Error:
            # Receiver may report a temporary play-info error while Spotify starts.
            info = {}
        if info.get("input") == "spotify" and (
            info.get("playback") == "play" or _supports_play(info)
        ):
            _same_listening(controller, house)
            # Confirm readiness again immediately before the single play mutation.
            info = _spotify_info(controller, ip)
            if info.get("input") == "spotify":
                if info.get("playback") == "play":
                    return
                if _supports_play(info):
                    _write(controller, ip, "netusb/setPlayback", {"playback": "play"})
                    for readback in range(5):
                        info = _spotify_info(controller, ip)
                        if (
                            info.get("input") == "spotify"
                            and info.get("playback") == "play"
                        ):
                            _same_listening(controller, house)
                            return
                        if readback < 4:
                            time.sleep(0.3)
                    raise Error("Spotify-afspelen niet bevestigd.")
        if attempt < 19:
            time.sleep(0.5)
    raise Error("Spotify is nog niet klaar om af te spelen.")


def select_leader_input(
    controller: GroupController,
    ip: str,
    source: object,
    observed: object,
    menu: object,
) -> str:
    controller.known(ip)
    if not isinstance(source, str) or menu not in ("player", "now_playing"):
        raise Error("Bron niet beschikbaar.")
    house = _house(controller, refresh_features=True)
    if (
        not isinstance(observed, str)
        or context(list(house.devices.values())) != observed
    ):
        raise Error("Spelerstatus gewijzigd; probeer opnieuw.")
    if house.active_leader() != ip:
        raise Error("Alleen de actieve groepsleider kan een bron kiezen.")
    device = house.devices[ip]
    if source not in choices(device, linked=bool(house.groups.get(ip)), menu=str(menu)):
        raise Error("Bron niet beschikbaar.")
    # Choosing the already selected source is a no-op; do not disturb paused playback.
    if device["status"].get("input") == source:
        return "Opdracht verzonden."
    _write(controller, ip, "main/setInput", {"input": source})
    _confirm_status(controller, ip, power="on", input=source)
    final = _confirm_groups(
        controller,
        house.groups,
        {other: house.group_id(other) for other in house.devices},
    )
    # Only the intended player's input may have changed.
    device["status"]["input"] = source
    if context(list(final.devices.values())) != context(list(house.devices.values())):
        raise Error("Spelerstatus gewijzigd; probeer opnieuw.")
    if source == "spotify":
        start_spotify(controller, final, ip)
    return "Opdracht verzonden."
