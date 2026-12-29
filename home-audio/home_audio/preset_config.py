"""Persistent, device-ID based listening presets."""

from typing import TYPE_CHECKING, cast
from unicodedata import category

from .types import Configuration, Error, JsonObject, Preset, PresetRoom

if TYPE_CHECKING:
    from .devices import DeviceController

ICONS = ("sun", "music", "radio", "home", "moon", "record", "tv")
SLOTS = tuple(f"preset_{n}" for n in range(1, 7))

# Only translate historical storage keys; no room names or default presets.
_LEGACY_SLOT_IDS: dict[str, str] = dict(
    zip(("morning", "daily_spots", "daily_net"), SLOTS[:3], strict=True)
)


def normalize_preset_slots(cfg: Configuration) -> None:
    """Migrate legacy IDs and independent playback to one source in memory."""
    presets = cfg.get("presets", [])
    ids = [_LEGACY_SLOT_IDS.get(p["id"], p["id"]) for p in presets]
    if len(set(ids)) != len(ids) or any(slot not in SLOTS for slot in ids):
        raise Error("Ongeldige of dubbele presetposities in configuratie.")
    for p, slot in zip(presets, ids, strict=True):
        p["id"] = slot
        # Older configurations stored two independent playback options.
        # Retain all rooms, their order, and volume; only the first source survives.
        legacy = cast(JsonObject, p)
        legacy.pop("mode", None)
        legacy.pop("exclusive", None)
        for room in p["rooms"][1:]:
            room["source"] = ""
    cfg["presets"] = sorted(presets, key=lambda p: SLOTS.index(p["id"]))


def resolve(controller: "DeviceController", identity: str) -> str:
    matches = [
        ip
        for ip, record in controller.cfg["devices"].items()
        if record.get("device_id") == identity
    ]
    if len(matches) != 1:
        raise Error("Ruimte niet uniek gevonden: " + identity)
    return matches[0]


def selectable_source(source: str) -> bool:
    return source.lower() not in ("", "mc_link", "airplay", "napster")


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
    rooms = raw.get("rooms")
    if slot not in SLOTS:
        raise Error("Ongeldige presetpositie.")
    if (
        not isinstance(name, str)
        or not 1 <= len(name.strip()) <= 40
        or any(category(char) == "Cc" for char in name.strip())
    ):
        raise Error("Gebruik een presetnaam van 1 tot 40 tekens.")
    if icon not in ICONS:
        raise Error("Ongeldig pictogram.")
    if not isinstance(rooms, list):
        raise Error("Ongeldige presetinstellingen.")
    if not 1 <= len(rooms) <= 10:
        raise Error("Kies 1 tot 10 ruimtes.")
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
        if i:
            source = ""
        elif (
            not isinstance(source, str)
            or not selectable_source(source)
            or source_for(source, meta) not in meta["inputs"]
        ):
            raise Error(
                "Bron niet beschikbaar: " + controller.cfg["devices"][ip]["name"]
            )
        if len(rooms) > 1 and i == 0 and not meta["link_server"]:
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
