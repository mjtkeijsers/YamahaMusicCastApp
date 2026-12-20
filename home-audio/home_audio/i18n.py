"""Translation catalogue and localization of app-owned HTTP responses."""

import json
import re
from typing import cast

from .types import ROOT, JsonObject

LANGUAGES = ("nl", "en", "de", "fr", "zh-Hant")
CATALOGUE = cast(
    dict[str, dict[str, dict[str, str]]],
    json.loads((ROOT / "static" / "translations.json").read_text(encoding="utf-8")),
)
SERVER = CATALOGUE["server"]


def _compile(key: str) -> re.Pattern[str]:
    fragments = re.split(r"(\{\w+\})", key)
    return re.compile(
        "".join(
            f"(?P<{part[1:-1]}>" + (r"\d+" if part == "{n}" else r".+?") + ")"
            if part.startswith("{") and part.endswith("}")
            else re.escape(part)
            for part in fragments
        ),
        re.DOTALL,
    )


PATTERNS = [
    (_compile(key), values)
    for key, values in sorted(SERVER.items(), key=lambda row: -len(row[0]))
    if "{" in key
]


def translate_message(message: str, language: str, depth: int = 0) -> str:
    """Translate known controller messages; retain user names and raw device details."""
    if language not in LANGUAGES or language == "nl" or depth > 3:
        return message
    if message in SERVER:
        return SERVER[message][language]
    for pattern, values in PATTERNS:
        match = pattern.fullmatch(message)
        if match:
            params = match.groupdict()
            if "detail" in params:
                params["detail"] = translate_message(
                    params["detail"], language, depth + 1
                )
            return values[language].format_map(params)
    return message


def localize_response(data: JsonObject, language: str) -> JsonObject:
    """Only translate presentation fields, never protocol identifiers or user content."""

    def fields(obj: JsonObject, keys: tuple[str, ...]) -> JsonObject:
        return {
            key: translate_message(value, language)
            if key in keys and isinstance(value, str)
            else value
            for key, value in obj.items()
        }

    result = fields(data, ("message", "error"))
    if isinstance(result.get("devices"), list):
        result["devices"] = [
            fields(d, ("error", "link_error", "speaker_error"))
            for d in result["devices"]
        ]
    return result


def browser_catalogue() -> bytes:
    return (
        "globalThis.HOME_TRANSLATIONS = " + json.dumps({"ui": CATALOGUE["ui"]}) + ";\n"
    ).encode()
