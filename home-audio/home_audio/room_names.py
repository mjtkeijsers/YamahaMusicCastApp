"""Names are display labels; listening presets bind to Yamaha device IDs."""

from typing import TYPE_CHECKING

from .speakers import validate_speaker_names
from .types import Error, JsonObject

if TYPE_CHECKING:
    from .devices import DeviceController

# Legacy room names are used only to discover the original preset assignments.
PRESET_ROLES = ("LP hoek", "Eethoek", "De Grieze", "De Zwarte")


def _role_candidates(controller: "DeviceController", role: str) -> list[str]:
    return [
        ip
        for ip, record in controller.cfg["devices"].items()
        if record["name"].strip().casefold() == role.casefold()
    ]


def remember_preset_devices(
    controller: "DeviceController", *, probe_missing: bool = True
) -> None:
    """Migrate each unambiguous old name once; never rebind an assigned role."""
    bindings = controller.cfg.setdefault("preset_devices", {})
    changed = False
    for role in PRESET_ROLES:
        if role in bindings:
            continue
        candidates = _role_candidates(controller, role)
        if len(candidates) != 1:
            continue
        ip = candidates[0]
        record = controller.cfg["devices"][ip]
        identity = record.get("device_id")
        if not identity:
            meta = controller.meta.get(ip)
            if meta is None and probe_missing:
                try:
                    meta = controller.probe(ip)
                    controller.meta[ip] = meta
                except Error:
                    continue
            identity = meta.get("device_id") if meta else None
        if not isinstance(identity, str) or not identity:
            continue
        if controller.meta.get(ip, {}).get("device_id", identity) != identity:
            continue
        if identity in bindings.values() or any(
            other != ip and d.get("device_id") == identity
            for other, d in controller.cfg["devices"].items()
        ):
            continue
        record["device_id"] = identity
        bindings[role] = identity
        changed = True
    if changed:
        controller.save()


def preset_rooms(controller: "DeviceController") -> dict[str, str]:
    """Resolve saved IDs to current known addresses, never back to names."""
    result = {}
    for role, identity in controller.cfg.get("preset_devices", {}).items():
        matches = [
            ip
            for ip, record in controller.cfg["devices"].items()
            if record.get("device_id") == identity
            and controller.meta.get(ip, {}).get("device_id", identity) == identity
        ]
        if len(matches) == 1:
            result[role] = matches[0]
    return result


def _protect_unbound_roles(
    controller: "DeviceController", names: dict[str, str]
) -> None:
    """Do not lose the old alias before its preset ID has been captured."""
    if "presets" in controller.cfg:
        return
    remember_preset_devices(controller)
    for role in PRESET_ROLES:
        if role in controller.cfg.get("preset_devices", {}):
            continue
        candidates = _role_candidates(controller, role)
        if len(candidates) == 1:
            ip = candidates[0]
            if ip in names and names[ip].casefold() != role.casefold():
                raise Error("Verbind eerst de Yamaha voor luisterpreset: " + role)


def _read_yamaha_name(controller: "DeviceController", ip: str) -> str:
    controller.known(ip)
    # Check the physical identity before trusting or writing a name at this IP.
    info = controller.api(ip, "system/getDeviceInfo")
    identity = info.get("device_id")
    record = controller.cfg["devices"][ip]
    expected = record.get("device_id") or controller.meta.get(ip, {}).get("device_id")
    if (
        not isinstance(identity, str)
        or not identity
        or (expected and expected != identity)
    ):
        raise Error(f"{ip}: apparaat-ID gewijzigd of onbekend; zoek apparaten opnieuw.")
    info = controller.api(ip, "system/getNameText", {"id": "main"})
    name = info.get("text")
    if info.get("id") != "main" or not isinstance(name, str) or not name.strip():
        raise Error(f"{ip}: Yamaha-naam ontbreekt.")
    record["device_id"] = identity
    return name


def _remember_name(controller: "DeviceController", ip: str, name: str) -> None:
    controller.cfg["devices"][ip]["name"] = name
    if ip in controller.meta:
        controller.meta[ip]["room"] = name


def save_settings(controller: "DeviceController", b: JsonObject) -> str:
    main, sat = b.get("main", ""), b.get("satellite", "")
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
        if value == controller.cfg["devices"][ip]["name"]:
            names[ip] = value
        elif sync:
            if not value or len(value.encode("utf-8")) > 64:
                raise Error(f"{ip}: gebruik 1 tot 64 UTF-8 bytes voor de Yamaha-naam.")
            names[ip] = value
        else:
            names[ip] = value[:60] or ip
    speaker_names = validate_speaker_names(controller, b.get("speaker_names", {}))
    _protect_unbound_roles(controller, names)

    if sync:
        changed = {
            ip: value
            for ip, value in names.items()
            if value != controller.cfg["devices"][ip]["name"]
        }
        # Complete all read-only validation before doing any hardware writes.
        existing = {ip: _read_yamaha_name(controller, ip) for ip in changed}
        saved = []
        for ip, value in changed.items():
            try:
                if existing[ip] != value:
                    controller.api(
                        ip, "system/setNameText", body={"id": "main", "text": value}
                    )
                    if _read_yamaha_name(controller, ip) != value:
                        raise Error("Yamaha-naam niet bevestigd.")
                _remember_name(controller, ip, value)
                controller.save()
                saved.append(value)
            except Error as exc:
                done = ", ".join(saved) or "geen"
                raise Error(
                    f"Naamwijziging niet voltooid voor {ip}. Bevestigd: {done}. "
                    f"Haal namen opnieuw op als de Yamaha mogelijk is gewijzigd. {exc}"
                ) from exc
    else:
        for ip, value in names.items():
            controller.cfg["devices"][ip]["name"] = value

    controller.cfg.update(main=main, satellite=sat)
    if show_vinyl is not None:
        controller.cfg["show_vinyl"] = show_vinyl
    for identity, labels in speaker_names.items():
        controller.cfg.setdefault("speaker_names", {}).setdefault(identity, {}).update(
            labels
        )
    controller.save()
    return "Instellingen opgeslagen."


def import_names(controller: "DeviceController") -> str:
    """Import all names, without writing any settings to the Yamaha devices."""
    names = {ip: _read_yamaha_name(controller, ip) for ip in controller.cfg["devices"]}
    _protect_unbound_roles(controller, names)
    for ip, name in names.items():
        _remember_name(controller, ip, name)
    controller.save()
    return f"{len(names)} Yamaha-namen opgehaald."
