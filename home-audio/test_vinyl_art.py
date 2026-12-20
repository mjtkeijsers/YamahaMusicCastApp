"""Regression tests for local artwork persistence and HTTP boundaries."""

import base64
import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from home_audio.vinyl_art import MAX_ART_BYTES, art_revision, read_art, set_art
from server import Controller, Error, make_handler

# Real 16x16 JPEG fixture; no runtime or test dependency on an image library.
JPEG = (
    "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRof"
    "Hh0aHBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/2wBDAQkJCQwLDBgNDRgyIRwh"
    "MjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjL/wAAR"
    "CAAQABADASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAA"
    "AgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkK"
    "FhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWG"
    "h4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl"
    "5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREA"
    "AgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYk"
    "NOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOE"
    "hYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk"
    "5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwDjaKKK9Q8c/9k="
)


class VinylArtTests(unittest.TestCase):
    def test_persistence_replacement_and_removal(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.json"
            c = Controller(False, path)
            c.cfg["show_vinyl"] = True
            original = c.cfg.copy()
            set_art(c.cfg, JPEG)
            c.save()
            restored = Controller(False, path)
            self.assertEqual(read_art(restored.cfg), base64.b64decode(JPEG))
            first = art_revision(restored.cfg)
            self.assertEqual(restored.state()["vinyl_art"], first)
            self.assertNotIn(JPEG, json.dumps(restored.state()))
            # Insert a valid JPEG comment before the final EOI marker.
            data = base64.b64decode(JPEG)
            new = data[:-2] + b"\xff\xfe\x00\x06test" + data[-2:]
            set_art(restored.cfg, base64.b64encode(new).decode())
            self.assertNotEqual(first, art_revision(restored.cfg))
            set_art(restored.cfg, None)
            restored.save()
            self.assertEqual(Controller(False, path).cfg, original)

    def test_invalid_images_do_not_replace_existing_art(self) -> None:
        c = Controller(True)
        set_art(c.cfg, JPEG)
        for value in (
            12,
            "not base64",
            base64.b64encode(b"<svg/>").decode(),
            base64.b64encode(b"\xff\xd8\xffbad").decode(),
            base64.b64encode(
                b"\xff\xd8\xff" + b"x" * MAX_ART_BYTES + b"\xff\xd9"
            ).decode(),
            "x" * (MAX_ART_BYTES * 2),
        ):
            with self.subTest(value_type=type(value)):
                with self.assertRaises(Error):
                    set_art(c.cfg, value)
                self.assertEqual(c.cfg.get("vinyl_art"), JPEG)
        c.cfg["vinyl_art"] = "corrupt"
        self.assertIsNone(read_art(c.cfg))

    def test_http_upload_fetch_remove_and_access_controls(self) -> None:
        c = Controller(True)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(c))
        worker = threading.Thread(target=srv.serve_forever, daemon=True)
        worker.start()
        base = f"http://127.0.0.1:{srv.server_port}"
        endpoint = base + "/api/vinyl-art"
        try:
            with urlopen(base + "/api/state") as result:
                token = json.load(result)["token"]
            headers = {"Content-Type": "application/json", "X-Home-Token": token}
            with self.assertRaises(HTTPError) as err:
                urlopen(endpoint)
            self.assertEqual(err.exception.code, 404)
            upload = json.dumps({"image": JPEG}).encode()
            for bad_headers in ({}, {**headers, "Origin": "http://example.org"}):
                with self.assertRaises(HTTPError) as err:
                    urlopen(Request(endpoint, upload, bad_headers))
                self.assertEqual(err.exception.code, 403)
            for bad_data in (b"{}", b"[]", b"x" * (MAX_ART_BYTES * 2)):
                with self.assertRaises(HTTPError) as err:
                    urlopen(Request(endpoint, bad_data, headers))
                self.assertEqual(err.exception.code, 400)
            with patch.object(c, "save", side_effect=OSError("disk full")):
                with self.assertRaises(HTTPError) as err:
                    urlopen(Request(endpoint, upload, headers))
                self.assertEqual(err.exception.code, 400)
                self.assertIsNone(read_art(c.cfg))
            with urlopen(Request(endpoint, upload, headers)) as result:
                self.assertEqual(json.load(result)["revision"], art_revision(c.cfg))
            with patch.object(c, "save", side_effect=OSError("disk full")):
                with self.assertRaises(HTTPError) as err:
                    urlopen(Request(endpoint, b'{"image": null}', headers))
                self.assertEqual(err.exception.code, 400)
                self.assertEqual(read_art(c.cfg), base64.b64decode(JPEG))
            with urlopen(endpoint + "?v=test") as result:
                self.assertEqual(result.headers["Content-Type"], "image/jpeg")
                self.assertEqual(result.headers["Cache-Control"], "no-store")
                self.assertEqual(result.read(), base64.b64decode(JPEG))
            with urlopen(base + "/api/state") as result:
                state = json.load(result)
                self.assertEqual(state["vinyl_art"], art_revision(c.cfg))
                self.assertNotIn(JPEG, json.dumps(state))
            with urlopen(Request(endpoint, b'{"image": null}', headers)) as result:
                self.assertEqual(result.status, 200)
            with self.assertRaises(HTTPError) as err:
                urlopen(endpoint)
            self.assertEqual(err.exception.code, 404)
        finally:
            srv.shutdown()
            srv.server_close()
            worker.join()
