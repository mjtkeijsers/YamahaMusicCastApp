"""Bounded same-origin proxy for the approved Yamaha Net Radio artwork host."""

import threading
import time
from collections import OrderedDict
from urllib.parse import urlsplit, urlunsplit
from urllib.request import ProxyHandler, Request, build_opener

from .transport import NoRedirect
from .types import Error

BYTE_LIMIT = 512 * 1024
CACHE_LIMIT = 8 * 1024 * 1024
CACHE_COUNT = 48
ARTWORK_OPENER = build_opener(ProxyHandler({}), NoRedirect())
UNAVAILABLE = "Radio-afbeelding niet beschikbaar."


def artwork_url(value: object) -> str:
    """Accept only the exact HTTPS host; upgrade legacy HTTP metadata locally."""
    if not isinstance(value, str) or len(value.encode("utf-8")) > 4096:
        raise Error(UNAVAILABLE)
    value = value.strip()
    if any(ord(c) < 33 or ord(c) == 127 or c == "\\" for c in value):
        raise Error(UNAVAILABLE)
    try:
        parts = urlsplit(value)
        scheme = parts.scheme.lower()
        allowed_hosts = (
            ("static.airable.io", "static.airable.io:80")
            if scheme == "http"
            else ("static.airable.io", "static.airable.io:443")
        )
        if (
            scheme not in ("http", "https")
            or parts.netloc.lower() not in allowed_hosts
            or parts.fragment
            or "#" in value
            or not parts.path.startswith("/")
        ):
            raise Error(UNAVAILABLE)
        return urlunsplit(("https", "static.airable.io", parts.path, parts.query, ""))
    except ValueError as exc:
        raise Error(UNAVAILABLE) from exc


def _raster_matches(data: bytes, mime: str) -> bool:
    # Never serve active SVG or a wrongly labelled document from the app origin.
    return (
        (mime == "image/png" and data.startswith(b"\x89PNG\r\n\x1a\n"))
        or (mime == "image/jpeg" and data.startswith(b"\xff\xd8\xff"))
        or (mime == "image/gif" and data.startswith((b"GIF87a", b"GIF89a")))
        or (mime == "image/webp" and data.startswith(b"RIFF") and data[8:12] == b"WEBP")
    )


def download_artwork(url: str) -> tuple[bytes, str]:
    # Validate again at the actual network boundary; HTTP is never requested.
    url = artwork_url(url)
    try:
        request = Request(
            url, headers={"Accept": "image/png,image/jpeg,image/gif,image/webp"}
        )
        deadline = time.monotonic() + 10
        with ARTWORK_OPENER.open(request, timeout=5) as response:
            mime = response.headers.get_content_type()
            length = response.headers.get("Content-Length")
            if (
                response.status != 200
                or response.geturl() != url
                or mime not in ("image/png", "image/jpeg", "image/gif", "image/webp")
                or (length is not None and not 0 < int(length) <= BYTE_LIMIT)
            ):
                raise Error(UNAVAILABLE)
            data = bytearray()
            while True:
                if time.monotonic() >= deadline:
                    raise Error(UNAVAILABLE)
                chunk = response.read1(min(16384, BYTE_LIMIT + 1 - len(data)))
                if not chunk:
                    break
                data.extend(chunk)
                if len(data) > BYTE_LIMIT:
                    raise Error(UNAVAILABLE)
        image = bytes(data)
        if not _raster_matches(image, mime):
            raise Error(UNAVAILABLE)
        return image, mime
    except Exception as exc:
        raise Error(UNAVAILABLE) from exc


class RadioArtworkCache:
    """Keep only bounded successful images; never hold the house command lock."""

    def __init__(self) -> None:
        self.items: OrderedDict[str, tuple[bytes, str]] = OrderedDict()
        self.cost = 0
        self.lock = threading.Lock()
        self.downloads = threading.BoundedSemaphore(4)

    def get(self, value: object) -> tuple[bytes, str]:
        url = artwork_url(value)
        with self.lock:
            if url in self.items:
                self.items.move_to_end(url)
                return self.items[url]
        # Failed/overloaded images retain the existing radio tile text fallback.
        if not self.downloads.acquire(blocking=False):
            raise Error(UNAVAILABLE)
        try:
            image = download_artwork(url)
        finally:
            self.downloads.release()
        with self.lock:
            if url in self.items:
                self.cost -= len(self.items.pop(url)[0])
            self.items[url] = image
            self.cost += len(image[0])
            while len(self.items) > CACHE_COUNT or self.cost > CACHE_LIMIT:
                self.cost -= len(self.items.popitem(last=False)[1][0])
        return image
