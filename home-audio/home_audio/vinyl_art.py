"""Local, optional JPEG artwork for the analogue vinyl source."""

import base64
import binascii
import hashlib

from .types import Configuration, Error

MAX_ART_BYTES = 192 * 1024
MAX_ART_REQUEST = 4 * ((MAX_ART_BYTES + 2) // 3) + 1024


def decode_art(value: object) -> bytes:
    if not isinstance(value, str) or len(value) > MAX_ART_REQUEST:
        raise Error("Ongeldige of te grote Vinyl-afbeelding.")
    try:
        data = base64.b64decode(value, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise Error("Ongeldige Vinyl-afbeelding.") from exc
    if (
        len(data) > MAX_ART_BYTES
        or not data.startswith(b"\xff\xd8\xff")
        or not data.endswith(b"\xff\xd9")
    ):
        raise Error("Gebruik een JPEG-afbeelding van maximaal 192 KiB.")
    return data


def read_art(cfg: Configuration) -> bytes | None:
    value = cfg.get("vinyl_art")
    if value is None:
        return None
    try:
        return decode_art(value)
    except Error:
        return None


def art_revision(cfg: Configuration) -> str | None:
    data = read_art(cfg)
    return hashlib.sha256(data).hexdigest() if data else None


def set_art(cfg: Configuration, image: object) -> str:
    if image is None:
        cfg.pop("vinyl_art", None)
        return "Vinyl-afbeelding verwijderd."
    cfg["vinyl_art"] = base64.b64encode(decode_art(image)).decode("ascii")
    return "Vinyl-afbeelding opgeslagen."
