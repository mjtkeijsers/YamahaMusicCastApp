"""Independent, capability-driven speaker A/B switching and local labels."""

from typing import TYPE_CHECKING

from .types import Error, JsonObject

if TYPE_CHECKING:
    from .devices import DeviceController

CHANNELS = {"a": "speaker_a", "b": "speaker_b"}
COMMANDS = {"a": "system/setSpeakerA", "b": "system/setSpeakerB"}


def read_speakers(controller: "DeviceController", ip: str) -> dict[str, bool]:
    status = controller.api(ip, "system/getFuncStatus")
    return {
        channel: status[key]
        for channel, key in CHANNELS.items()
        if isinstance(status.get(key), bool)
    }


def speaker_snapshot(controller: "DeviceController", d: JsonObject) -> None:
    """A speaker-status failure must not make the entire receiver offline."""
    ip = d["ip"]
    meta = controller.meta.get(ip, {})
    if d["online"]:
        try:
            values = read_speakers(controller, ip)
            meta["speaker_channels"] = list(values)
            d["speakers"] = values
        except Error as exc:
            d["speaker_error"] = str(exc)
    if "speakers" not in d:
        d["speakers"] = {key: None for key in meta.get("speaker_channels", [])}
    identity = d.get("device_id")
    d["speaker_names"] = (
        controller.cfg.get("speaker_names", {}).get(identity, {})
        if isinstance(identity, str)
        else {}
    )


def switch_speaker(controller: "DeviceController", b: JsonObject) -> str:
    ip, identity = b.get("ip"), b.get("device_id")
    channel, enabled = b.get("channel"), b.get("enabled")
    if (
        not isinstance(ip, str)
        or not isinstance(identity, str)
        or not isinstance(channel, str)
        or channel not in CHANNELS
        or not isinstance(enabled, bool)
    ):
        raise Error("Ongeldige luidsprekeropdracht.")
    d = controller.ready(ip)
    # Check the receiver identity freshly before ever changing a physical output.
    expected = controller.cfg["devices"][ip].get("device_id")
    if (
        d.get("device_id") != identity
        or (expected and expected != identity)
        or controller.api(ip, "system/getDeviceInfo").get("device_id") != identity
    ):
        raise Error("Apparaat-ID gewijzigd; zoek apparaten opnieuw.")
    if d["status"]["power"] != "on":
        raise Error("Zet de versterker eerst aan.")
    if channel not in read_speakers(controller, ip):
        raise Error("Luidsprekeruitgang niet beschikbaar.")
    controller.api(ip, COMMANDS[channel], {"enable": str(enabled).lower()})
    if read_speakers(controller, ip).get(channel) is not enabled:
        raise Error("Luidsprekerstatus niet bevestigd; controleer de versterker.")
    name = (
        controller.cfg.get("speaker_names", {})
        .get(identity, {})
        .get(channel, "Speakers " + channel.upper())
    )
    return name + (" aan." if enabled else " uit.")


def validate_speaker_names(
    controller: "DeviceController", requested: object
) -> dict[str, dict[str, str]]:
    """Validate labels without issuing any hardware writes."""
    if not isinstance(requested, dict):
        raise Error("Ongeldige luidsprekernamen.")
    known = {
        meta["device_id"]: set(meta.get("speaker_channels", []))
        for ip, meta in controller.meta.items()
        if ip in controller.cfg["devices"] and meta.get("device_id")
    }
    result: dict[str, dict[str, str]] = {}
    for identity, names in requested.items():
        if identity not in known or not isinstance(names, dict):
            raise Error("Onbekende versterker voor luidsprekernamen.")
        labels: dict[str, str] = {}
        for channel, raw in names.items():
            if channel not in known[identity] or not isinstance(raw, str):
                raise Error("Ongeldige luidsprekernaam.")
            label = raw.strip()
            if len(label) > 40:
                raise Error("Gebruik maximaal 40 tekens voor een luidsprekernaam.")
            labels[channel] = label or "Speakers " + channel.upper()
        result[identity] = labels
    return result
