import argparse
import json
import re
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from .controller import Controller
from .demo_session import DemoSessions
from .i18n import browser_catalogue, localize_response
from .preset_config import ICONS
from .radio_artwork import RadioArtworkCache
from .radio_search import verified_radio_search
from .room_names import NameEditError, refresh_room_names
from .transport import local_ip
from .types import ROOT, Error, JsonObject
from .vinyl_art import MAX_ART_REQUEST, art_revision, read_art, set_art
from .volume_steps import step_volumes


def make_handler(
    controller: Controller, *, live_test: bool = False
) -> type[BaseHTTPRequestHandler]:
    live_controller = controller
    live_token = secrets.token_urlsafe(32)
    demos = DemoSessions()
    radio_art = RadioArtworkCache()

    class Handler(BaseHTTPRequestHandler):
        def send(
            self,
            data: JsonObject | bytes,
            status: int = 200,
            ctype: str = "application/json",
        ) -> None:
            if not isinstance(data, bytes):
                data = json.dumps(
                    localize_response(data, self.headers.get("X-Home-Language", "nl")),
                    ensure_ascii=False,
                ).encode()
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(data)

        def allowed_host(self) -> bool:
            host = self.headers.get("Host", "").split(":")[0]
            if host == "localhost" or host == "127.0.0.1":
                return True
            try:
                local_ip(host)
                return True
            except Error:
                return False

        def page(self, *, embedded_demo: bool = False) -> None:
            page = (ROOT / "static" / "index.html").read_bytes()
            if embedded_demo or live_controller.demo or live_test:
                page = page.replace(b"/concento.png?v=1", b"/concento-blue.png?v=1")
                page = page.replace(b"/concento-tab", b"/concento-blue-tab")
            if live_test and not live_controller.demo and not embedded_demo:
                page = page.replace(
                    b'id="liveTest" class="live-test" hidden',
                    b'id="liveTest" class="live-test"',
                )
            if embedded_demo:
                page = page.replace(
                    b'id="demo" class="demo" hidden', b'id="demo" class="demo"'
                )
                page = page.replace(b'id="exitDemo" hidden', b'id="exitDemo"')
                page = page.replace(
                    b'id="exitDemoSettings" hidden', b'id="exitDemoSettings"'
                )
                page = page.replace(b'id="startDemo"', b'id="startDemo" hidden')
            return self.send(page, ctype="text/html; charset=utf-8")

        def route(self, path: str) -> tuple[Controller, str, str, str | None] | None:
            # Unknown/expired demo routes fail closed: NEVER route to live.
            if path.startswith("/demo/"):
                match = re.fullmatch(r"/demo/([A-Za-z0-9_-]{32})(/.*)", path)
                if match is None:
                    return None
                key, endpoint = match.groups()
                session = demos.get(key)
                if session is None:
                    return None
                return session.controller, session.token, endpoint, key
            return live_controller, live_token, path, None

        def do_GET(self) -> None:
            if not self.allowed_host():
                return self.send({"error": "Open via het lokale IP-adres."}, 403)
            path = urlsplit(self.path).path
            if re.fullmatch(r"/demo/[A-Za-z0-9_-]{32}/", path):
                # Even an expired demo page shows the explicit Exit button;
                # every API request in that namespace still fails closed.
                return self.page(embedded_demo=True)
            route = self.route(path)
            if route is None:
                return self.send({"error": "Demomodus verlopen."}, 404)
            controller, token, path, demo_key = route

            if path == "/api/now-playing":
                try:
                    query = parse_qs(urlsplit(self.path).query)
                    ip = controller.known(query.get("ip", [""])[0])
                    return self.send(controller.api(ip, "netusb/getPlayInfo"))
                except Exception as e:
                    return self.send({"error": str(e)}, 400)

            if path == "/api/radio-list":
                try:
                    query = parse_qs(urlsplit(self.path).query)
                    ip = controller.known(query.get("ip", [""])[0])
                    recent = controller.api(ip, "netusb/getRecentInfo").get(
                        "recent_info", []
                    )
                    presets = controller.api(ip, "netusb/getPresetInfo").get(
                        "preset_info", []
                    )
                    return self.send({"recent": recent, "presets": presets})
                except Exception as e:
                    return self.send({"error": str(e)}, 400)
            if path == "/api/radio-artwork":
                if demo_key is not None:
                    return self.send({"error": "Niet gevonden"}, 404)
                try:
                    query = parse_qs(urlsplit(self.path).query)
                    image, mime = radio_art.get(query.get("url", [""])[0])
                    return self.send(image, ctype=mime)
                except Error as exc:
                    return self.send({"error": str(exc)}, 404)
            if path == "/api/vinyl-art":
                with controller.lock:
                    art = read_art(controller.cfg)
                if art is None:
                    return self.send({"error": "Geen Vinyl-afbeelding."}, 404)
                return self.send(art, ctype="image/jpeg")
            if path == "/api/state":
                try:
                    with controller.lock:
                        if parse_qs(urlsplit(self.path).query).get("refresh_names") == [
                            "1"
                        ]:
                            refresh_room_names(controller)
                        return self.send({**controller.state(), "token": token})
                except OSError as exc:
                    return self.send({"error": str(exc)}, 400)
            if path == "/translations.js":
                return self.send(
                    browser_catalogue(), ctype="application/javascript; charset=utf-8"
                )
            if path == "/":
                return self.page()
            if path == "/favicon.ico":
                # Browsers may request the conventional fallback regardless
                # of the explicit icon links. Honor the current route's mode.
                name = (
                    "concento-blue-tab.ico"
                    if controller.demo or live_test
                    else "concento-tab.ico"
                )
                return self.send(
                    (ROOT / "static" / name).read_bytes(), ctype="image/x-icon"
                )
            files = {
                "/i18n.js": ("i18n.js", "application/javascript; charset=utf-8"),
                "/app.js": ("app.js", "application/javascript; charset=utf-8"),
                "/room-order.js": (
                    "room-order.js",
                    "application/javascript; charset=utf-8",
                ),
                "/preset-layout.js": (
                    "preset-layout.js",
                    "application/javascript; charset=utf-8",
                ),
                "/style.css": ("style.css", "text/css; charset=utf-8"),
                "/icon.svg": ("icon.svg", "image/svg+xml"),
                "/classic-linux.png": ("classic-linux.png", "image/png"),
                "/classic-silver.png": ("classic-silver.png", "image/png"),
                "/classic-blue.png": ("classic-blue.png", "image/png"),
                "/concento.png": ("concento.png", "image/png"),
                "/concento-blue.png": ("concento-blue.png", "image/png"),
            }
            files.update(
                {
                    f"/{name}": (name, ctype)
                    for prefix in ("concento-tab", "concento-blue-tab")
                    for name, ctype in (
                        (f"{prefix}-16.png", "image/png"),
                        (f"{prefix}-32.png", "image/png"),
                        (f"{prefix}.ico", "image/x-icon"),
                    )
                }
            )
            files.update(
                {
                    f"/preset-icons/{icon}.png": (
                        f"preset-icons/{icon}.png",
                        "image/png",
                    )
                    for icon in (*ICONS, "resync")
                }
            )
            if path in files:
                name, ctype = files[path]
                return self.send((ROOT / "static" / name).read_bytes(), ctype=ctype)
            return self.send({"error": "Niet gevonden"}, 404)

        def do_POST(self) -> None:
            if not self.allowed_host():
                return self.send({"error": "Niet toegestaan"}, 403)
            route = self.route(self.path)
            if route is None:
                return self.send({"error": "Demomodus verlopen."}, 404)
            controller, token, path, demo_key = route
            if (
                path
                not in (
                    "/api/action",
                    "/api/vinyl-art",
                    "/api/radio-search",
                    "/api/volume-step",
                    "/api/volume-drag",
                    "/api/demo/start",
                    "/api/demo/exit",
                )
                or self.headers.get("X-Home-Token") != token
                or (path == "/api/demo/start" and demo_key is not None)
                or (path == "/api/demo/exit" and demo_key is None)
            ):
                return self.send({"error": "Niet toegestaan"}, 403)
            origin = self.headers.get("Origin")
            if origin and origin != "http://" + self.headers["Host"]:
                return self.send({"error": "Onjuiste origin"}, 403)
            try:
                n = int(self.headers.get("Content-Length", 0))
                artwork = path == "/api/vinyl-art"
                limit = MAX_ART_REQUEST if artwork else 32000
                if not 0 < n < limit:
                    raise Error("Ongeldige aanvraag.")
                b = json.loads(self.rfile.read(n))
                if path == "/api/demo/start":
                    key = demos.create(self.headers.get("X-Home-Language", "nl"))
                    return self.send({"path": f"/demo/{key}/"})
                if path == "/api/demo/exit" and demo_key is not None:
                    with controller.lock:
                        demos.close(demo_key)
                    return self.send({"message": "Demomodus afgesloten."})
                with controller.lock:
                    if artwork:
                        if not isinstance(b, dict) or "image" not in b:
                            raise Error("Ongeldige aanvraag.")
                        previous = controller.cfg.get("vinyl_art")
                        msg = set_art(controller.cfg, b["image"])
                        try:
                            controller.save()
                        except OSError:
                            if previous is None:
                                controller.cfg.pop("vinyl_art", None)
                            else:
                                controller.cfg["vinyl_art"] = previous
                            raise Error(
                                "Vinyl-afbeelding kon niet worden opgeslagen."
                            ) from None
                        result = {
                            "message": msg,
                            "revision": art_revision(controller.cfg),
                        }
                    elif path in ("/api/volume-step", "/api/volume-drag"):
                        if not isinstance(b, dict):
                            raise Error("Ongeldige aanvraag.")
                        result = step_volumes(
                            controller,
                            b.get("rooms"),
                            drag=path == "/api/volume-drag",
                        )
                    elif path == "/api/radio-search":
                        if not isinstance(b, dict):
                            raise Error("Ongeldige aanvraag.")
                        result = verified_radio_search(controller, b)
                    else:
                        result = {"message": controller.dispatch(b)}
                self.send(result)
            except NameEditError as exc:
                self.send({"error": str(exc), "failed_name_ip": exc.ip}, 400)
            except Exception as e:
                self.send({"error": str(e)}, 400)

    return Handler


def main() -> None:
    p = argparse.ArgumentParser()
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--demo", action="store_true")
    mode.add_argument(
        "--live-test",
        action="store_true",
        help="Blue test icon and warning; commands affect real Yamaha players.",
    )
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--config", default=str(ROOT / "config.json"))
    args = p.parse_args()
    c = Controller(args.demo, args.config)
    print(
        f"Concento Linux: http://127.0.0.1:{args.port} | "
        + (
            "DEMO"
            if args.demo
            else "LIVE TEST — REAL PLAYERS"
            if args.live_test
            else "LIVE"
        ),
        flush=True,
    )
    print(
        "Op iPhone: gebruik het LAN IPv4-adres van deze computer. Alleen vertrouwd thuisnetwerk.",
        flush=True,
    )
    ThreadingHTTPServer(
        (args.host, args.port), make_handler(c, live_test=args.live_test)
    ).serve_forever()
