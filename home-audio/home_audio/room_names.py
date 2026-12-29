"""Verified Yamaha room names, with local caches and explicit identity-bound edits."""

import hashlib
import json
from typing import TYPE_CHECKING
from unicodedata import category

from .speakers import validate_speaker_names
from .types import Error, JsonObject

if TYPE_CHECKING:
    from .devices import DeviceController


class NameEditError(Error):
    def __init__(self, ip: str, message: str) -> None:
        super().__init__(message)
        self.ip = ip


def _check_identity(controller: "DeviceController", ip: str) -> str:
    controller.known(ip)
    identity = controller.api(ip, "system/getDeviceInfo").get("device_id")
    expected = controller.cfg["devices"][ip].get("device_id")
    if (
        not isinstance(identity, str)
        or not identity
        or identity != expected
        or sum(
            r.get("device_id") == identity for r in controller.cfg["devices"].values()
        )
        != 1
    ):
        raise Error(f"{ip}: apparaat-ID gewijzigd of onbekend; zoek apparaten opnieuw.")
    return identity


def _valid_name(name: object, ip: str) -> str:
    if isinstance(name, str):
        name = name.strip()
        try:
            if 1 <= len(name.encode("utf-8")) <= 64 and not any(
                category(ch) == "Cc" for ch in name
            ):
                return name
        except UnicodeEncodeError:
            pass
    raise Error(f"{ip}: gebruik 1 tot 64 UTF-8 bytes voor de Yamaha-naam.")


def _read_yamaha_name(controller: "DeviceController", ip: str) -> str:
    _check_identity(controller, ip)
    info = controller.api(ip, "system/getNameText", {"id": "main"})
    if info.get("id") != "main":
        raise Error(f"{ip}: Yamaha-naam ontbreekt.")
    return _valid_name(info.get("text"), ip)


def _remember_name(controller: "DeviceController", ip: str, name: str) -> None:
    controller.cfg["devices"][ip]["name"] = name
    if ip in controller.meta:
        controller.meta[ip]["room"] = name


def refresh_room_names(controller: "DeviceController") -> None:
    """Read each known player without waking it; keep cached names on failure."""
    changed = False
    for ip, record in controller.cfg["devices"].items():
        try:
            name = _read_yamaha_name(controller, ip)
        except Error:
            continue
        if name != record["name"]:
            _remember_name(controller, ip, name)
            changed = True
    if changed:
        controller.save()


def settings_context(controller: "DeviceController") -> str:
    """Bind the form to structural settings; each name edit has its own baseline."""
    cfg = controller.cfg
    values = [
        [(ip, record.get("device_id")) for ip, record in cfg["devices"].items()],
        cfg["main"],
        cfg["satellite"],
        cfg.get("show_vinyl"),
        cfg.get("speaker_names", {}),
    ]
    return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()


def _save_changed_names(controller: "DeviceController", edits: object) -> None:
    if not isinstance(edits, dict):
        raise Error("Ongeldige namen.")
    prepared: dict[str, tuple[str, str]] = {}
    # Preflight only deliberately edited players, before any hardware write.
    for ip, edit in edits.items():
        controller.known(ip)
        try:
            record = controller.cfg["devices"][ip]
            if (
                not isinstance(edit, dict)
                or not isinstance(edit.get("original"), str)
                or not record.get("device_id")
                or edit.get("identity") != record.get("device_id")
            ):
                raise Error("Ongeldige naam.")
            value = _valid_name(edit.get("name"), ip)
            original = edit["original"]
            if value == original:
                continue
            if record["name"] not in (original, value):
                raise Error(f"{ip}: naam gewijzigd; open Instellingen opnieuw.")
            actual = _read_yamaha_name(controller, ip)
            if actual not in (original, value):
                raise Error(f"{ip}: naam gewijzigd; open Instellingen opnieuw.")
            prepared[ip] = (value, actual)
        except Error as exc:
            raise NameEditError(ip, str(exc)) from exc

    saved = []
    for ip, (value, actual) in prepared.items():
        try:
            # Recheck the identity and current name immediately before writing.
            current = _read_yamaha_name(controller, ip)
            if current not in (actual, value):
                raise Error(f"{ip}: naam gewijzigd; open Instellingen opnieuw.")
            if current != value:
                controller.api(
                    ip, "system/setNameText", body={"id": "main", "text": value}
                )
                if _read_yamaha_name(controller, ip) != value:
                    raise Error("Yamaha-naam niet bevestigd.")
            _remember_name(controller, ip, value)
            controller.save()
            saved.append(value)
        except (Error, OSError) as exc:
            done = ", ".join(saved) or "—"
            raise NameEditError(
                ip,
                f"Naamwijziging niet voltooid voor {ip}. Bevestigd: {done}. "
                f"Haal namen opnieuw op als de Yamaha mogelijk is gewijzigd. {exc}",
            ) from exc


def save_settings(controller: "DeviceController", b: JsonObject) -> str:
    if (
        "names" in b
        or "sync_yamaha" in b
        or (
            "settings_context" in b
            and b["settings_context"] != settings_context(controller)
        )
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
    speaker_names = validate_speaker_names(controller, b.get("speaker_names", {}))
    _save_changed_names(controller, b.get("name_edits", {}))

    controller.cfg.update(main=main, satellite=sat)
    if show_vinyl is not None:
        controller.cfg["show_vinyl"] = show_vinyl
    for identity, labels in speaker_names.items():
        controller.cfg.setdefault("speaker_names", {}).setdefault(identity, {}).update(
            labels
        )
    controller.save()
    return "Instellingen opgeslagen."
