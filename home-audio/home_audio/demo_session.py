"""Isolated, memory-only reviewer demos. Never reuse the live controller."""

import secrets
import threading
import time
from dataclasses import dataclass
from typing import cast

from .controller import Controller
from .demo import Demo
from .types import Error

_LABELS = {
    "nl": ("Woonkamer", "Kantoor", "Slaapkamer", "Radio ochtend", "Spotify dag"),
    "en": ("Living room", "Office", "Bedroom", "Morning radio", "Daytime Spotify"),
    "de": ("Wohnzimmer", "Büro", "Schlafzimmer", "Radio am Morgen", "Spotify am Tag"),
    "fr": ("Salon", "Bureau", "Chambre", "Radio du matin", "Spotify en journée"),
    "zh-Hant": ("客廳", "書房", "臥室", "晨間廣播", "日間 Spotify"),
}


def example_demo(language: str) -> Controller:
    controller = Controller(True)
    fake = cast(Demo, controller.api)
    a, b, _, y, _ = fake.devices
    ips = (a, b, y)
    names = _LABELS.get(language, _LABELS["nl"])
    fake.devices = {ip: fake.devices[ip] for ip in ips}
    for ip, name in zip(ips, names[:3], strict=True):
        fake.devices[ip]["room_name"] = name
        fake.devices[ip]["status"]["power"] = "on" if ip == a else "standby"
    controller.cfg["devices"] = {
        ip: {"name": name, "device_id": ip}
        for ip, name in zip(ips, names[:3], strict=True)
    }
    controller.cfg.update(main=a, satellite="", show_vinyl=True)
    controller.cfg["presets"] = [
        {
            "id": "preset_1",
            "name": names[3],
            "icon": "radio",
            "rooms": [
                {"device_id": a, "source": "net_radio", "volume": 25},
                {"device_id": y, "source": "", "volume": 30},
            ],
        },
        {
            "id": "preset_2",
            "name": names[4],
            "icon": "music",
            "rooms": [
                {"device_id": b, "source": "spotify", "volume": 25},
                {"device_id": a, "source": "", "volume": 25},
            ],
        },
    ]
    return controller


@dataclass
class Session:
    controller: Controller
    token: str
    touched: float


class DemoSessions:
    """Bound the number/lifetime of idle demo controllers without affecting live."""

    def __init__(self) -> None:
        self.sessions: dict[str, Session] = {}
        self.lock = threading.Lock()

    def _expire(self, now: float) -> None:
        for key in list(self.sessions):
            if now - self.sessions[key].touched > 7200:
                del self.sessions[key]

    def create(self, language: str) -> str:
        now = time.monotonic()
        with self.lock:
            self._expire(now)
            if len(self.sessions) >= 16:
                raise Error("Demomodus niet beschikbaar.")
            key = secrets.token_urlsafe(24)
            self.sessions[key] = Session(
                example_demo(language), secrets.token_urlsafe(32), now
            )
            return key

    def get(self, key: str) -> Session | None:
        now = time.monotonic()
        with self.lock:
            self._expire(now)
            session = self.sessions.get(key)
            if session:
                session.touched = now
            return session

    def close(self, key: str) -> None:
        with self.lock:
            self.sessions.pop(key, None)
