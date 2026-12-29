"""Explicit, verified Now Playing standby and identity-based resume."""

import hashlib
import json
from copy import deepcopy
from typing import cast

from .groups import GroupController
from .listening import ListeningPlan, activate_listening
from .player_power import (
    AmbiguousSource,
    House,
    _batch_error,
    _confirm_groups,
    _house,
    _range,
    _read_house,
    _remove,
    _standby_rooms,
)
from .preset_config import selectable_source, source_for
from .recovery import (
    _remember,
    dashboard_observation,
    recover_standby,
    recovery_available,
    verified_house,
)
from .types import ZERO, Error, JsonObject, Preset

INVALID = "Geen geldige luisterselectie om te hervatten."


def _vinyl_ids(controller: GroupController) -> list[str]:
    ips = [controller.cfg["main"], controller.cfg["satellite"]]
    if not ips[0]:
        return []
    ids = []
    for ip in filter(None, ips):
        identity = controller.cfg["devices"].get(ip, {}).get("device_id")
        if not identity or identity in ids:
            return []
        ids.append(identity)
    return ids


def _vinyl_scope(controller: GroupController, house: House) -> list[str]:
    ips = [ip for ip in (controller.cfg["main"], controller.cfg["satellite"]) if ip]
    if not _vinyl_ids(controller):
        return []
    if set(ips) != {ip for ip in house.devices if house.powered(ip)}:
        return []
    if any(house.group_id(ip) != ZERO for ip in ips):
        return []
    if house.devices[ips[0]]["status"].get("input") != "phono":
        return []
    if len(ips) > 1 and house.devices[ips[1]]["status"].get("input") not in (
        "cd",
        "line_cd",
    ):
        return []
    return ips


def _capture(
    controller: GroupController, house: House, preferred: Preset | None
) -> JsonObject | None:
    vinyl = _vinyl_scope(controller, house)
    if len(vinyl) == 2:
        return {"kind": "vinyl", "ids": _vinyl_ids(controller)}
    try:
        leader = house.active_leader()
    except AmbiguousSource:
        # Explicit all-off is safe, but independent sources have no single resume selection.
        return None
    if not leader:
        return None
    d = house.devices[leader]
    source = d["status"].get("input")
    if (
        not isinstance(source, str)
        or not selectable_source(source)
        or source not in d["inputs"]
    ):
        return None
    peers = house.groups.get(leader, set())
    if not all(house.powered(ip) for ip in peers):
        return None
    identity = d["device_id"]
    followers = [house.devices[ip]["device_id"] for ip in house.devices if ip in peers]
    matches = [
        p
        for p in controller.cfg.get("presets", [])
        if p["rooms"]
        and p["rooms"][0]["device_id"] == identity
        and source_for(p["rooms"][0]["source"], d) == source
        and {r["device_id"] for r in p["rooms"][1:]} == set(followers)
    ]
    if preferred is not None and preferred in matches:
        return {"kind": "preset", "preset": deepcopy(preferred)}
    if vinyl:
        return {"kind": "vinyl", "ids": _vinyl_ids(controller)}
    if len(matches) == 1:
        return {"kind": "preset", "preset": deepcopy(matches[0])}
    return {
        "kind": "manual",
        "rooms": [{"device_id": identity, "source": source}]
        + [{"device_id": peer, "source": ""} for peer in followers],
    }


def remember_player_off(
    controller: GroupController, house: House, ip: str, preferred: Preset | None
) -> None:
    """Only capture a complete listening scope after its verified shutdown."""
    if {i for i in house.devices if house.powered(i)} != {ip} | {
        peer for peer in house.groups.get(ip, set()) if house.powered(peer)
    } or house.leader(ip) != ip:
        return
    final = _house(controller)
    if any(final.powered(i) for i in final.devices):
        return
    _remember(controller, _capture(controller, house, preferred))


def _plan(controller: GroupController, house: House) -> ListeningPlan:
    selection = controller.cfg.get("standby_selection")
    if not isinstance(selection, dict):
        raise Error(INVALID)
    kind = selection.get("kind")
    if kind == "preset":
        preset = selection.get("preset")
        if not isinstance(preset, dict) or preset not in controller.cfg.get(
            "presets", []
        ):
            raise Error(INVALID)
        rooms, name = preset.get("rooms"), preset.get("name")
        if not isinstance(name, str) or not name:
            raise Error(INVALID)
    elif kind == "manual":
        rooms, name = selection.get("rooms"), None
    elif kind == "vinyl":
        ids = _vinyl_ids(controller)
        if not ids or selection.get("ids") != ids:
            raise Error(INVALID)
        rooms = [
            {"device_id": identity, "source": "phono" if index == 0 else "cd"}
            for index, identity in enumerate(ids)
        ]
        name = None
    else:
        raise Error(INVALID)
    if not isinstance(rooms, list) or not 1 <= len(rooms) <= 10:
        raise Error(INVALID)
    linked = len(rooms) > 1 and kind != "vinyl"
    prepared: list[tuple[str, str, float | None]] = []
    seen = set()
    for index, room in enumerate(cast(list[JsonObject], rooms)):
        if not isinstance(room, dict):
            raise Error(INVALID)
        identity, source = room.get("device_id"), room.get("source")
        if not isinstance(identity, str) or not identity or identity in seen:
            raise Error(INVALID)
        seen.add(identity)
        matches = [
            ip for ip, d in house.devices.items() if d.get("device_id") == identity
        ]
        if len(matches) != 1:
            raise Error(INVALID)
        ip = matches[0]
        d = house.devices[ip]
        if "power" not in d["functions"]:
            raise Error(INVALID)
        if linked and index > 0:
            if source != "" or "mc_link" not in d["inputs"]:
                raise Error(INVALID)
        elif (
            not isinstance(source, str)
            or not selectable_source(source)
            or source_for(source, d) not in d["inputs"]
        ):
            raise Error(INVALID)
        if linked and index == 0 and not d["link_server"]:
            raise Error(INVALID)
        volume = room.get("volume")
        if volume is not None:
            if (
                kind != "preset"
                or not isinstance(volume, (int, float))
                or isinstance(volume, bool)
                or not 0 <= volume <= 100
            ):
                raise Error(INVALID)
            _range(d, standby=True)
        prepared.append((ip, source_for(source, d), volume))
    return ListeningPlan(prepared, linked, name)


def dashboard_context(controller: GroupController, observed: str | None) -> str | None:
    if observed is None:
        return None
    data = [
        observed,
        controller.cfg.get("standby_selection"),
        controller.cfg.get("presets"),
        controller.cfg["main"],
        controller.cfg["satellite"],
    ]
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def _shutdown_scopes(house: House) -> list[str]:
    """Every active room's verified group or standalone scope, including stale MC Link input."""
    return sorted({house.leader(ip) for ip in house.devices if house.powered(ip)})


def dashboard_available(controller: GroupController, devices: list[JsonObject]) -> bool:
    if dashboard_observation(controller, devices) is None:
        return False
    house = verified_house({d["ip"]: d for d in devices})
    if house is None:
        return recovery_available(devices)
    try:
        scopes = _shutdown_scopes(house)
        if scopes:
            return all(
                "power" in house.devices[ip]["functions"]
                for leader in scopes
                for ip in {leader} | house.groups.get(leader, set())
            )
        _plan(controller, house)
        return True
    except (Error, KeyError, TypeError, AttributeError):
        return False


def dashboard_power(
    controller: GroupController,
    observed: object,
    preferred: Preset | None,
) -> str:
    devices = _read_house(controller, refresh_features=True)
    if (
        not isinstance(observed, str)
        or dashboard_context(
            controller, dashboard_observation(controller, list(devices.values()))
        )
        != observed
    ):
        raise Error("Spelerstatus gewijzigd; probeer opnieuw.")
    if not devices:
        raise Error(INVALID)
    house = verified_house(devices)
    if house is None:
        recover_standby(controller, devices)
        return "Alle apparaten in standby."
    if not any(house.powered(ip) for ip in house.devices):
        activate_listening(controller, house, _plan(controller, house))
        return "Luisterselectie hervat."
    scopes = _shutdown_scopes(house)
    if any(
        "power" not in house.devices[ip]["functions"]
        for leader in scopes
        for ip in {leader} | house.groups.get(leader, set())
    ):
        raise Error("Stroomregeling niet beschikbaar.")
    selection = _capture(controller, house, preferred)
    vinyl = _vinyl_scope(controller, house)
    # All-off addresses only the originally observed active scopes. Clear
    # their distribution first; independent power writes can then overlap.
    targets = {
        ip for leader in scopes for ip in {leader} | house.groups.get(leader, set())
    }
    try:
        first = vinyl[0] if vinyl else house.active_leader()
    except AmbiguousSource:
        first = None
    current = house
    for leader in scopes:
        if leader in current.groups:
            detached = {leader} | current.groups[leader]
            before = current
            current = _remove(controller, current, leader, current.groups[leader])
            if any(
                before.powered(ip) != current.powered(ip)
                for ip in before.devices
                if ip not in detached
            ):
                raise Error("Spelerstatus gewijzigd; probeer opnieuw.")
    errors = _standby_rooms(controller, current, sorted(targets), first=first)
    if errors:
        raise Error("Opdracht niet bevestigd: " + _batch_error(current, errors))
    final = _confirm_groups(
        controller, current.groups, {ip: current.group_id(ip) for ip in current.devices}
    )
    if any(final.powered(ip) for ip in final.devices):
        raise Error("MusicCast-topologie niet bevestigd.")
    _remember(controller, selection)
    return "Alle apparaten in standby."
