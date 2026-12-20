"""Persistent, device-ID based listening presets and one-time migration."""

from typing import TYPE_CHECKING

from .types import Error, JsonObject, Preset, PresetRoom

if TYPE_CHECKING:
    from .devices import DeviceController

ICONS = ("sun", "music", "radio", "home", "moon", "record")
SLOTS = ("morning", "daily_spots", "daily_net")


def resolve(controller: "DeviceController", identity: str) -> str:
    matches = [
        ip
        for ip, record in controller.cfg["devices"].items()
        if record.get("device_id") == identity
    ]
    if len(matches) != 1:
        raise Error("Ruimte niet uniek gevonden: " + identity)
    return matches[0]


def migrate(controller: "DeviceController") -> None:
    if "presets" in controller.cfg or not controller.cfg["devices"]:
        return
    bindings = controller.cfg.get("preset_devices", {})
    definitions = [
        ("morning", "Morning Mood", "sun", "spotify", ["De Zwarte"]),
        (
            "daily_spots",
            "Daily Spots",
            "music",
            "spotify",
            ["LP hoek", "Eethoek", "De Grieze"],
        ),
        (
            "daily_net",
            "Daily Net",
            "radio",
            "net_radio",
            ["LP hoek", "Eethoek", "De Grieze"],
        ),
    ]
    presets: list[Preset] = []
    for slot, name, icon, source, roles in definitions:
        if all(role in bindings for role in roles):
            rooms: list[PresetRoom] = [
                {"device_id": bindings[role], "source": source if i == 0 else ""}
                for i, role in enumerate(roles)
            ]
            presets.append(
                {
                    "id": slot,
                    "name": name,
                    "icon": icon,
                    "mode": "linked" if len(rooms) > 1 else "separate",
                    "exclusive": True,
                    "rooms": rooms,
                }
            )
    controller.cfg["presets"] = presets
    controller.save()


def source_for(source: str, device: JsonObject) -> str:
    if source == "cd" and "line_cd" in device["inputs"]:
        return "line_cd"
    return source


def save_preset(controller: "DeviceController", raw: object) -> str:
    if not isinstance(raw, dict):
        raise Error("Ongeldige preset.")
    slot = raw.get("id")
    name = raw.get("name")
    icon = raw.get("icon")
    mode = raw.get("mode")
    exclusive = raw.get("exclusive")
    rooms = raw.get("rooms")
    if slot not in SLOTS:
        raise Error("Ongeldige presetpositie.")
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 40:
        raise Error("Gebruik een presetnaam van 1 tot 40 tekens.")
    if icon not in ICONS or mode not in ("linked", "separate"):
        raise Error("Ongeldig pictogram of afspeelmodus.")
    if not isinstance(exclusive, bool) or not isinstance(rooms, list):
        raise Error("Ongeldige presetinstellingen.")
    if not 1 <= len(rooms) <= 10 or (mode == "linked" and len(rooms) < 2):
        raise Error("Kies ruimtes; voor Link minstens twee.")
    clean: list[PresetRoom] = []
    seen: set[str] = set()
    for i, room in enumerate(rooms):
        if not isinstance(room, dict):
            raise Error("Ongeldige ruimte.")
        identity = room.get("device_id")
        if not isinstance(identity, str) or not identity or identity in seen:
            raise Error("Kies verschillende bekende ruimtes.")
        seen.add(identity)
        ip = resolve(controller, identity)
        meta = controller.meta.get(ip) or controller.probe(ip)
        if meta.get("device_id") != identity:
            raise Error("Apparaat-ID gewijzigd; zoek apparaten opnieuw.")
        source = room.get("source", "")
        if mode == "linked" and i:
            source = ""
        elif (
            not isinstance(source, str)
            or source == "mc_link"
            or source_for(source, meta) not in meta["inputs"]
        ):
            raise Error(
                "Bron niet beschikbaar: " + controller.cfg["devices"][ip]["name"]
            )
        if mode == "linked" and i == 0 and not meta["link_server"]:
            raise Error("Dit apparaat kan geen groepsleider zijn.")
        item: PresetRoom = {"device_id": identity, "source": source}
        volume = room.get("volume")
        if volume is not None:
            if type(volume) not in (int, float) or not 0 <= volume <= 100:
                raise Error("Volume moet tussen 0 en 100% liggen.")
            rng = meta["volume_range"]
            if "min" not in rng or "max" not in rng:
                raise Error("Volumebereik onbekend.")
            item["volume"] = volume
        clean.append(item)
    preset: Preset = {
        "id": slot,
        "name": name.strip(),
        "icon": icon,
        "mode": mode,
        "exclusive": exclusive,
        "rooms": clean,
    }
    existing = [p for p in controller.cfg.get("presets", []) if p["id"] != slot]
    controller.cfg["presets"] = sorted(
        [*existing, preset], key=lambda p: SLOTS.index(p["id"])
    )
    controller.save()
    return "Preset opgeslagen."


def delete_preset(controller: "DeviceController", slot: object) -> str:
    if slot not in SLOTS:
        raise Error("Ongeldige presetpositie.")
    controller.cfg["presets"] = [
        p for p in controller.cfg.get("presets", []) if p["id"] != slot
    ]
    controller.save()
    return "Preset verwijderd."
