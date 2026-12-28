import ipaddress
import json
import socket
import time
from typing import Any
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from .types import Error, JsonObject


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


OPENER = build_opener(ProxyHandler({}), NoRedirect())


def local_ip(value: str) -> str:
    try:
        ip = ipaddress.IPv4Address(value)
    except ValueError as exc:
        raise Error("Gebruik een geldig lokaal IPv4-adres.") from exc
    if not any(
        ip in ipaddress.IPv4Network(n)
        for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
    ):
        raise Error("Alleen particuliere IPv4-adressen zijn toegestaan.")
    return str(ip)


def call(
    ip: str, path: str, params: JsonObject | None = None, body: JsonObject | None = None
) -> JsonObject:
    url = "http://" + local_ip(ip) + "/YamahaExtendedControl/v1/" + path
    if params:
        # Match the native client: integer volume steps must not be sent as "25.0".
        volume = params.get("volume")
        if (
            path == "main/setVolume"
            and isinstance(volume, float)
            and volume.is_integer()
        ):
            params = {**params, "volume": int(volume)}
        url += "?" + urlencode(params)
    req = Request(
        url,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json", "X-AppName": "HomeAudio/1.0"},
    )
    try:
        with OPENER.open(req, timeout=3) as r:
            data = json.loads(r.read(512000))
    except Exception as e:
        raise Error(f"{ip}: {path}: {e}") from e
    if not isinstance(data, dict) or data.get("response_code") != 0:
        raise Error(
            f"{ip}: {path}: Yamaha-code {data.get('response_code') if isinstance(data, dict) else 'onbekend'}"
        )
    return data


def discover() -> list[str]:
    message = b'M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: "ssdp:discover"\r\nMX: 2\r\nST: urn:schemas-upnp-org:device:MediaRenderer:1\r\n\r\n'
    found = set()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(0.4)
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
        s.sendto(message, ("239.255.255.250", 1900))
        s.sendto(message, ("239.255.255.250", 1900))
        end = time.monotonic() + 3
        while time.monotonic() < end:
            try:
                _, addr = s.recvfrom(65535)
                found.add(local_ip(addr[0]))
            except (TimeoutError, Error):
                pass
    return sorted(found)
