from pathlib import Path
from typing import Any, Protocol, TypeAlias, TypedDict

# Yamaha responses and browser requests are dynamic JSON at the API boundary.
JsonObject: TypeAlias = dict[str, Any]
Topology: TypeAlias = dict[str, JsonObject]

ROOT = Path(__file__).resolve().parent.parent
ZERO = "0" * 32


class Error(Exception):
    """An expected controller or device error."""


class _DeviceName(TypedDict):
    name: str


class DeviceRecord(_DeviceName, total=False):
    device_id: str | None


class _RequiredConfiguration(TypedDict):
    devices: dict[str, DeviceRecord]
    main: str
    satellite: str


class _RequiredPresetRoom(TypedDict):
    device_id: str
    source: str


class PresetRoom(_RequiredPresetRoom, total=False):
    volume: float


class Preset(TypedDict):
    id: str
    name: str
    icon: str
    mode: str
    exclusive: bool
    rooms: list[PresetRoom]


class Configuration(_RequiredConfiguration, total=False):
    preset_devices: dict[str, str]
    presets: list[Preset]
    show_vinyl: bool
    speaker_names: dict[str, dict[str, str]]


class YamahaTransport(Protocol):
    def __call__(
        self,
        ip: str,
        path: str,
        params: JsonObject | None = None,
        body: JsonObject | None = None,
    ) -> JsonObject: ...
