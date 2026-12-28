"""Names are display labels; listening presets bind to Yamaha device IDs."""

import hashlib
import json
from typing import TYPE_CHECKING

from .speakers import validate_speaker_names
from .types import Error, JsonObject

if TYPE_CHECKING:
    from .devices import DeviceController


def _check_identity(controller: "DeviceController", ip: str) -> str:
    controller.known(ip)
    identity = controller.api(ip, "system/getDeviceInfo").get("device_id")
    expected = controller.cfg["devices"][ip].get("device_id")
    if not isinstance(identity, str) or not identity or identity != expected:
        raise Error(f"{ip}: apparaat-ID gewijzigd of onbekend; zoek apparaten opnieuw.")
    return identity


def _read_yamaha_name(controller: "DeviceController", ip: str) -> str:
    # Validate the saved physical identity before trusting the receiver name.
    _check_identity(controller, ip)
    info = controller.api(ip, "system/getNameText", {"id": "main"})
    name = info.get("text")
    if info.get("id") != "main" or not isinstance(name, str) or not name.strip():
        raise Error(f"{ip}: Yamaha-naam ontbreekt.")
    return name


def _remember_name(controller: "DeviceController", ip: str, name: str) -> None:
    controller.cfg["devices"][ip]["name"] = name
    if ip in controller.meta:
        controller.meta[ip]["room"] = name


def settings_context(controller: "DeviceController") -> str:
    """Bind the settings form to shared saved settings, not live power or volume."""
    cfg = controller.cfg
    values = [
        cfg["devices"],
        cfg["main"],
        cfg["satellite"],
        cfg.get("show_vinyl"),
        cfg.get("speaker_names", {}),
    ]
    return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()


def save_settings(controller: "DeviceController", b: JsonObject) -> str:
    if "settings_context" in b and b["settings_context"] != settings_context(
        controller
    ):
        raise Error("Instellingen gewijzigd; open Instellingen opnieuw.")
    main = b.get("main", controller.cfg["main"])
    sat = b.get("satellite", controller.cfg["satellite"])
    for ip in (main, sat):
        if ip:
            controller.known(ip)
    if main and main == sat:
        raise Error("Main en Satellite moeten verschillen.")
    show_vinyl = b.get("show_vinyl")
    if show_vinyl is not None and not isinstance(show_vinyl, bool):
        raise Error("Ongeldige Vinyl-instelling.")
    sync = b.get("sync_yamaha", False)
    if not isinstance(sync, bool):
        raise Error("Ongeldige naaminstelling.")
    requested = b.get("names", {})
    if not isinstance(requested, dict):
        raise Error("Ongeldige namen.")
    names: dict[str, str] = {}
    for ip, raw in requested.items():
        controller.known(ip)
        if not isinstance(raw, str):
            raise Error("Ongeldige naam.")
        value = raw.strip()
        names[ip] = (
            value
            if sync or value == controller.cfg["devices"][ip]["name"]
            else value[:60] or ip
        )
    speaker_names = validate_speaker_names(controller, b.get("speaker_names", {}))

    if sync:
        # Compare *every* configured room, even when its local field was untouched.
        names = {
            ip: names.get(ip, record["name"].strip())
            for ip, record in controller.cfg["devices"].items()
        }
        identities = [
            record.get("device_id") for record in controller.cfg["devices"].values()
        ]
        if any(not identity for identity in identities) or len(set(identities)) != len(
            identities
        ):
            raise Error("Apparaat-ID gewijzigd; zoek apparaten opnieuw.")
        for ip, value in names.items():
            if not value or len(value.encode("utf-8")) > 64:
                raise Error(f"{ip}: gebruik 1 tot 64 UTF-8 bytes voor de Yamaha-naam.")
        # Complete all read-only validation before doing any hardware writes.
        existing = {ip: _read_yamaha_name(controller, ip) for ip in names}
        saved = []
        for ip, value in names.items():
            if existing[ip] == value:
                continue
            try:
                _check_identity(controller, ip)
                controller.api(
                    ip, "system/setNameText", body={"id": "main", "text": value}
                )
                if _read_yamaha_name(controller, ip) != value:
                    raise Error("Yamaha-naam niet bevestigd.")
                # Persist only confirmed hardware changes if a later receiver fails.
                _remember_name(controller, ip, value)
                controller.save()
                saved.append(value)
            except Error as exc:
                done = ", ".join(saved) or "geen"
                raise Error(
                    f"Naamwijziging niet voltooid voor {ip}. Bevestigd: {done}. "
                    f"Haal namen opnieuw op als de Yamaha mogelijk is gewijzigd. {exc}"
                ) from exc
    for ip, value in names.items():
        _remember_name(controller, ip, value)

    controller.cfg.update(main=main, satellite=sat)
    if show_vinyl is not None:
        controller.cfg["show_vinyl"] = show_vinyl
    for identity, labels in speaker_names.items():
        controller.cfg.setdefault("speaker_names", {}).setdefault(identity, {}).update(
            labels
        )
    controller.save()
    if sync:
        return "Instellingen opgeslagen; Yamaha-namen bevestigd."
    return "Instellingen opgeslagen."


def import_names(controller: "DeviceController") -> str:
    """Import all names, without writing any settings to the Yamaha devices."""
    names = {ip: _read_yamaha_name(controller, ip) for ip in controller.cfg["devices"]}
    for ip, name in names.items():
        _remember_name(controller, ip, name)
    controller.save()
    return f"{len(names)} Yamaha-namen opgehaald."
