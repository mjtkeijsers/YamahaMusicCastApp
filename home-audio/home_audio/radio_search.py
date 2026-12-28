"""Browse the Yamaha Net Radio catalogue without changing its playback group."""

import time
from collections.abc import Callable
from dataclasses import dataclass

from .devices import DeviceController
from .groups import GroupController
from .sources import media_context
from .types import Error, JsonObject

PAGE_SIZE = 8
SELECT = 2
PLAY = 4
SEARCH = 8


@dataclass
class RadioPage:
    layer: int
    total: int
    index: int
    name: str
    items: list[JsonObject]


def list_page(controller: DeviceController, ip: str, index: int = 0) -> RadioPage:
    data = controller.api(
        ip,
        "netusb/getListInfo",
        {
            "input": "net_radio",
            "index": index,
            "size": PAGE_SIZE,
            "lang": "en",
            "list_id": "main",
        },
    )
    layer, total, start = (data.get(key) for key in ("menu_layer", "max_line", "index"))
    items = data.get("list_info")
    if (
        data.get("input", "net_radio") != "net_radio"
        or type(layer) is not int
        or not 0 <= layer <= 15
        or type(total) is not int
        or not 0 <= total <= 65000
        or type(start) is not int
        or start != index
        or not isinstance(items, list)
        or len(items) != min(PAGE_SIZE, max(0, total - index))
        or any(
            not isinstance(item, dict)
            or type(item.get("attribute")) is not int
            or not isinstance(item.get("text"), str)
            for item in items
        )
    ):
        raise Error("Ongeldige Yamaha-radiolijst.")
    return RadioPage(layer, total, start, str(data.get("menu_name", "")), items)


def control(
    controller: DeviceController, ip: str, operation: str, index: int | None = None
) -> None:
    # Yamaha rejects zone on menu navigation (response code 4).
    params: JsonObject = {"list_id": "main", "type": operation}
    if operation == "play":
        params["zone"] = "main"
    if index is not None:
        params["index"] = index
    controller.api(ip, "netusb/setListControl", params)


def find_entry(
    controller: DeviceController, ip: str, page: RadioPage, search: bool
) -> int | None:
    # Top-level service menus are small; do not recursively crawl the catalogue.
    for index in range(0, min(page.total, 64), PAGE_SIZE):
        current = page if index == 0 else list_page(controller, ip, index)
        if (current.layer, current.name, current.total) != (
            page.layer,
            page.name,
            page.total,
        ):
            raise Error("Radiolijst gewijzigd. Zoek opnieuw.")
        for offset, item in enumerate(current.items):
            if search and item["attribute"] & SEARCH:
                return index + offset
            if (
                not search
                and item["attribute"] & SELECT
                and item["text"].strip().casefold()
                in ("radio", "stations", "internet radio")
            ):
                return index + offset
    return None


def start_search(controller: DeviceController, ip: str, query: str) -> RadioPage:
    page = list_page(controller, ip)
    # The Yamaha browse cursor is shared with other controllers. Return to root.
    for _ in range(15):
        if page.layer == 0:
            break
        control(controller, ip, "return")
        parent = list_page(controller, ip)
        if parent.layer >= page.layer:
            raise Error("Radiolijst gewijzigd. Zoek opnieuw.")
        page = parent
    search_index = find_entry(controller, ip, page, True)
    if search_index is None:
        radio_index = find_entry(controller, ip, page, False)
        if radio_index is not None:
            control(controller, ip, "select", radio_index)
            page = list_page(controller, ip)
            search_index = find_entry(controller, ip, page, True)
    if search_index is None:
        raise Error("Dit apparaat biedt geen ondersteunde radiozoekfunctie.")
    controller.api(
        ip,
        "netusb/setSearchString",
        body={
            "list_id": "main",
            "string": query,
            "index": search_index,
        },
    )
    for attempt in range(5):
        if attempt:
            time.sleep(0.3)
        result = list_page(controller, ip)
        if result.layer > page.layer:
            return result
    raise Error("Yamaha heeft geen zoekresultatenlijst geopend.")


def verified_radio_search(controller: GroupController, body: JsonObject) -> JsonObject:
    ip = controller.known(body.get("ip", ""))
    observed = media_context(controller, ip, body.get("power_context"))
    return radio_search(
        controller, body, lambda: media_context(controller, ip, observed)
    )


def radio_search(
    controller: DeviceController,
    body: JsonObject,
    before_play: Callable[[], str] | None = None,
) -> JsonObject:
    ip = controller.known(body.get("ip", ""))
    status = controller.api(ip, "main/getStatus")
    if status.get("power") != "on" or status.get("input") != "net_radio":
        raise Error("Selecteer eerst Net Radio.")
    query = body.get("query")
    offset = body.get("offset", 0)
    operation = body.get("operation", "search")
    if (
        not isinstance(query, str)
        or not 1 <= len(query.strip()) <= 100
        or type(offset) is not int
        or not 0 <= offset < 65000
        or operation not in ("search", "play")
        or (operation == "search" and offset % PAGE_SIZE != 0)
    ):
        raise Error("Ongeldige aanvraag.")
    query = query.strip().casefold()
    # Replay the search for every page/selection rather than trusting a shared
    # mutable browse cursor or retaining unbounded server-side sessions.
    first = start_search(controller, ip, query)
    if offset and offset >= first.total:
        raise Error("Radiolijst gewijzigd. Zoek opnieuw.")
    # getListInfo only accepts page-aligned indexes (0, 8, 16, ...).
    # setListControl/play still expects the original absolute station index.
    page_index = offset - offset % PAGE_SIZE
    page = list_page(controller, ip, page_index) if page_index else first
    if (page.layer, page.name, page.total) != (first.layer, first.name, first.total):
        raise Error("Radiolijst gewijzigd. Zoek opnieuw.")
    if operation == "play":
        position = offset - page.index
        selected = page.items[position] if position < len(page.items) else {}
        if (
            selected.get("text") != body.get("name")
            or not selected.get("attribute", 0) & PLAY
        ):
            raise Error("Radiolijst gewijzigd. Zoek opnieuw.")
        if before_play is not None:
            before_play()
        control(controller, ip, "play", offset)
        return {"message": "Station geselecteerd."}
    return {
        "results": [
            {
                "index": offset + i,
                "text": item["text"],
                "thumbnail": item.get("thumbnail", ""),
            }
            for i, item in enumerate(page.items)
            if item["attribute"] & PLAY and query in item["text"].casefold()
        ],
        "next": offset + PAGE_SIZE if offset + PAGE_SIZE < page.total else None,
    }
