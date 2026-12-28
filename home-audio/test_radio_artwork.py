"""Artwork tests use synthetic responses and never contact the internet."""

import io
import unittest
from email.message import Message
from unittest.mock import patch
from urllib.request import Request

from home_audio.radio_artwork import (
    BYTE_LIMIT,
    RadioArtworkCache,
    artwork_url,
    download_artwork,
)
from home_audio.types import Error

URL = "https://static.airable.io/test.png"
PNG = b"\x89PNG\r\n\x1a\n" + b"test"


class Response(io.BytesIO):
    def __init__(
        self,
        data: bytes = PNG,
        mime: str = "image/png",
        *,
        url: str = URL,
        status: int = 200,
        length: str | None = None,
    ) -> None:
        super().__init__(data)
        self.headers = Message()
        self.headers["Content-Type"] = mime
        if length is not None:
            self.headers["Content-Length"] = length
        self.url = url
        self.status = status

    def geturl(self) -> str:
        return self.url


class RadioArtworkTests(unittest.TestCase):
    def test_exact_host_and_legacy_upgrade(self) -> None:
        self.assertEqual(artwork_url("http://static.airable.io:80/test.png"), URL)
        self.assertEqual(artwork_url("https://STATIC.AIRABLE.IO:443/test.png"), URL)
        for value in (
            None,
            "http://127.0.0.1/a",
            "https://static.airable.io.evil/a",
            "https://static.airable.io@evil/a",
            "https://evil@static.airable.io/a",
            "https://static.airable.io:444/a",
            URL + "#fragment",
            "https://static.airable.io/\na",
            "https://static.airable.io/\\a",
            "file:///test",
            URL + "a" * 4096,
        ):
            with self.subTest(value=value), self.assertRaises(Error):
                artwork_url(value)

    def test_download_uses_https_and_checks_type(self) -> None:
        with patch(
            "home_audio.radio_artwork.ARTWORK_OPENER.open", return_value=Response()
        ) as opener:
            self.assertEqual(
                download_artwork("http://static.airable.io:80/test.png"),
                (PNG, "image/png"),
            )
            request = opener.call_args.args[0]
            self.assertIsInstance(request, Request)
            self.assertEqual(request.full_url, URL)
            self.assertEqual(opener.call_args.kwargs["timeout"], 5)

    def test_rejects_redirect_wrong_type_invalid_data_and_oversize(self) -> None:
        for response in (
            Response(url="https://evil.example/"),
            Response(status=302),
            Response(mime="image/svg+xml"),
            Response(b"<html>"),
            Response(length="0"),
            Response(length=str(BYTE_LIMIT + 1)),
            Response(PNG + b"x" * BYTE_LIMIT),
        ):
            with (
                self.subTest(response=response),
                patch(
                    "home_audio.radio_artwork.ARTWORK_OPENER.open",
                    return_value=response,
                ),
                self.assertRaises(Error),
            ):
                download_artwork(URL)

    def test_cache_normalizes_keys_and_evicts_oldest(self) -> None:
        cache = RadioArtworkCache()
        with (
            patch(
                "home_audio.radio_artwork.download_artwork",
                return_value=(PNG, "image/png"),
            ) as download,
            patch("home_audio.radio_artwork.CACHE_COUNT", 2),
        ):
            self.assertEqual(cache.get(URL), (PNG, "image/png"))
            cache.get("http://static.airable.io:80/test.png")
            self.assertEqual(download.call_count, 1)
            cache.get(URL + "?id=2")
            cache.get(URL + "?id=3")
            self.assertNotIn(URL, cache.items)
            self.assertEqual(cache.cost, 2 * len(PNG))

    def test_failure_is_not_cached(self) -> None:
        cache = RadioArtworkCache()
        with patch(
            "home_audio.radio_artwork.download_artwork",
            side_effect=[Error("unavailable"), (PNG, "image/png")],
        ):
            with self.assertRaises(Error):
                cache.get(URL)
            self.assertEqual(cache.get(URL), (PNG, "image/png"))
