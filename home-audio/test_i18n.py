"""Translation completeness and localized HTTP behavior."""

import ast
import json
import re
import threading
import unittest
from html.parser import HTMLParser
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from home_audio.i18n import CATALOGUE, LANGUAGES, localize_response, translate_message
from home_audio.types import ROOT
from server import Controller, make_handler


class Markup(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.keys: set[str] = set()
        self.stack: list[tuple[str, bool]] = []
        self.unmarked: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        for key, value in attrs:
            if key.startswith("data-i18n") and value:
                self.keys.add(value)
            if key in ("aria-label", "alt") and value:
                self.assert_marked_attribute(a, key, value)
        if tag not in (
            "area",
            "base",
            "br",
            "col",
            "embed",
            "hr",
            "img",
            "input",
            "link",
            "meta",
            "param",
            "source",
            "track",
            "wbr",
        ):
            self.stack.append(
                (tag, "data-i18n" in a or tag in ("script", "style", "svg"))
            )

    def assert_marked_attribute(
        self, attrs: dict[str, str | None], key: str, value: str
    ) -> None:
        if not attrs.get("data-i18n-" + key):
            self.unmarked.append(value)

    def handle_endtag(self, tag: str) -> None:
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break

    def handle_data(self, data: str) -> None:
        text = data.strip()
        if (
            any(char.isalpha() for char in text)
            and not any(marked for _, marked in self.stack)
            and not re.fullmatch(r"\d+\.\d+\.\d+(?:\.dev\d+|rc\d+)?", text)
            and text
            not in {
                "Home Audio",
                "Concento Linux",
                "MusicCast",
                "MusicCast Link",
                "Nederlands",
                "English",
                "Deutsch",
                "Français",
                "繁體中文",
            }
        ):
            self.unmarked.append(text)


class TranslationTests(unittest.TestCase):
    def test_about_version_matches_package_version(self) -> None:
        project = (ROOT.parent / "pyproject.toml").read_text()
        match = re.search(r'^version = "([^"]+)"$', project, re.MULTILINE)
        assert match is not None
        version = match.group(1)
        page = (ROOT / "static" / "index.html").read_text()
        self.assertIn(f'id="appVersion">{version}</b>', page)

    def test_complete_catalogue_and_placeholders(self) -> None:
        for section in CATALOGUE.values():
            for key, translations in section.items():
                with self.subTest(key=key):
                    self.assertEqual(set(translations), set(LANGUAGES))
                    expected = set(re.findall(r"\{\w+\}", key))
                    for value in translations.values():
                        self.assertTrue(value.strip())
                        self.assertEqual(set(re.findall(r"\{\w+\}", value)), expected)

    def test_frontend_keys_and_static_text(self) -> None:
        html = Markup()
        html.feed((ROOT / "static" / "index.html").read_text(encoding="utf-8"))
        self.assertEqual(html.unmarked, [])
        js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
        keys = set(re.findall(r"(?<![\w])t\('([^']+)'", js))
        self.assertFalse((keys | html.keys) - CATALOGUE["ui"].keys())
        # A new raw human-readable button, confirmation, toast or exception must
        # use t(), rather than silently bypassing the catalogue.
        for match in re.finditer(
            r"\b(?:btn|confirm|toast|Error)\(\s*['\"]([^'\"]+)['\"]", js
        ):
            self.assertFalse(any(char.isalpha() for char in match[1]), match[1])

    def test_new_literal_controller_errors_need_translation(self) -> None:
        for path in (ROOT / "home_audio").glob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Name)
                    and node.func.id == "Error"
                    and node.args
                    and isinstance(node.args[0], ast.Constant)
                    and isinstance(node.args[0].value, str)
                ):
                    self.assertIn(
                        node.args[0].value,
                        CATALOGUE["server"],
                        f"{path.name}:{node.lineno}",
                    )

    def test_known_messages_names_and_unknown_details(self) -> None:
        self.assertEqual(
            translate_message("LP hoek geactiveerd.", "en"), "LP hoek activated."
        )
        self.assertEqual(
            translate_message("2 Yamaha-apparaten gevonden.", "zh-Hant"),
            "找到 2 個 Yamaha 裝置。",
        )
        self.assertEqual(
            translate_message(
                "Link mislukt; herstel geprobeerd: Bron niet beschikbaar.", "en"
            ),
            "Link failed; recovery attempted: Source unavailable.",
        )
        self.assertEqual(
            translate_message("raw device failure 42", "fr"), "raw device failure 42"
        )
        self.assertEqual(
            translate_message("Preset opgeslagen.", "unknown"), "Preset opgeslagen."
        )
        raw = {
            "devices": [
                {
                    "name": "Preset opgeslagen.",
                    "error": "Bron niet beschikbaar.",
                    "status": {"input": "phono"},
                }
            ]
        }
        actual = localize_response(raw, "de")
        self.assertEqual(actual["devices"][0]["error"], "Quelle nicht verfügbar.")
        self.assertEqual(actual["devices"][0]["name"], raw["devices"][0]["name"])
        self.assertEqual(raw["devices"][0]["error"], "Bron niet beschikbaar.")

    def test_http_catalogue_and_language_header(self) -> None:
        srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(Controller(True)))
        worker = threading.Thread(target=srv.serve_forever, daemon=True)
        worker.start()
        base = f"http://127.0.0.1:{srv.server_port}"
        try:
            with urlopen(base + "/translations.js") as response:
                self.assertIn(b"HOME_TRANSLATIONS", response.read())
                self.assertIn("javascript", response.headers["Content-Type"])
            with urlopen(base + "/i18n.js") as response:
                self.assertIn(b"setLanguage", response.read())
            for icon in (
                "sun",
                "moon",
                "home",
                "record",
                "tv",
                "music",
                "radio",
                "resync",
            ):
                with urlopen(base + f"/preset-icons/{icon}.png") as response:
                    self.assertEqual(response.headers["Content-Type"], "image/png")
                    self.assertEqual(response.read(8), b"\x89PNG\r\n\x1a\n")
            with self.assertRaises(HTTPError) as err:
                urlopen(base + "/preset-icons/not-a-preset.png")
            self.assertEqual(err.exception.code, 404)
            with urlopen(base + "/api/state") as response:
                token = json.load(response)["token"]
            for lang in LANGUAGES:
                headers = {
                    "X-Home-Token": token,
                    "Content-Type": "application/json",
                    "X-Home-Language": lang,
                }
                with self.assertRaises(HTTPError) as err:
                    urlopen(
                        Request(base + "/api/action", b'{"action":"bogus"}', headers)
                    )
                self.assertEqual(
                    json.load(err.exception)["error"],
                    CATALOGUE["server"]["Onbekende actie."][lang],
                )
                with urlopen(
                    Request(base + "/api/action", b'{"action":"alloff"}', headers)
                ) as response:
                    self.assertEqual(
                        json.load(response)["message"],
                        CATALOGUE["server"]["Alle apparaten in standby."][lang],
                    )
        finally:
            srv.shutdown()
            srv.server_close()
            worker.join()
