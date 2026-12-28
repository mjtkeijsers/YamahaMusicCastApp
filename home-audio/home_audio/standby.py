"""Explicit, verified Now Playing standby and identity-based resume."""

import hashlib
import json
import math
import uuid
from copy import deepcopy
from dataclasses import dataclass
from typing import cast

from .groups import GroupController
from .player_power import (
    House,
    _clear_client,
    _confirm_groups,
    _confirm_status,
    _house,
    _identity,
    _range,
    _remove,
    _switch_off,
    _validate,
    _write,
    context,
)
from .preset_config import selectable_source, source_for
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
    leader = house.active_leader()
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
        if p["rooms"][0]["device_id"] == identity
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


def _remember(controller: GroupController, selection: JsonObject | None) -> None:
    previous = controller.cfg.get("standby_selection")
    if previous == selection:
        return
    if selection is None:
        controller.cfg.pop("standby_selection", None)
    else:
        controller.cfg["standby_selection"] = selection
    try:
        controller.save()
    except OSError:
        if previous is None:
            controller.cfg.pop("standby_selection", None)
        else:
            controller.cfg["standby_selection"] = previous
        raise Error("Luisterselectie kon niet worden opgeslagen.") from None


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


@dataclass
class ResumePlan:
    rooms: list[tuple[str, str, float | None]]
    linked: bool
    name: str | None


def _plan(controller: GroupController, house: House) -> ResumePlan:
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
    return ResumePlan(prepared, linked, name)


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


def dashboard_available(controller: GroupController, devices: list[JsonObject]) -> bool:
    if not devices or context(devices) is None:
        return False
    if any(
        d.get("device_id") != controller.cfg["devices"][d["ip"]].get("device_id")
        or not d.get("device_id")
        for d in devices
    ):
        return False
    if len({d["device_id"] for d in devices}) != len(devices):
        return False
    try:
        house = _validate({d["ip"]: d for d in devices})
        if any(d["status"].get("power") not in ("on", "standby") for d in devices):
            return False
        vinyl = _vinyl_scope(controller, house)
        if vinyl:
            return all("power" in house.devices[ip]["functions"] for ip in vinyl)
        leader = house.active_leader()
        if leader:
            return all(
                "power" in house.devices[ip]["functions"]
                for ip in {leader} | house.groups.get(leader, set())
            )
        _plan(controller, house)
        return True
    except (Error, KeyError, TypeError, AttributeError):
        return False


def _resume(controller: GroupController, house: House, plan: ResumePlan) -> None:
    # All preflight is complete. Detach dormant distributions before waking any room.
    for leader in sorted(house.groups):
        house = _remove(controller, house, leader, house.groups[leader])
    for ip, _, _ in plan.rooms:
        if ip in house.dormant:
            _clear_client(controller, ip)
            ids = {other: house.group_id(other) for other in house.devices}
            ids[ip] = ZERO
            house = _confirm_groups(controller, house.groups, ids)
    ids = {ip: house.group_id(ip) for ip in house.devices}
    if any(house.powered(ip) for ip in house.devices):
        raise Error("Spelerstatus gewijzigd; probeer opnieuw.")
    selected = set()
    for ip, source, volume in plan.rooms:
        _write(controller, ip, "main/setPower", {"power": "on"})
        _confirm_status(controller, ip, power="on")
        selected.add(ip)
        fresh = _confirm_groups(controller, {}, ids)
        if {i for i in fresh.devices if fresh.powered(i)} != selected:
            raise Error("Spelerstatus gewijzigd; probeer opnieuw.")
        if volume is not None:
            d = fresh.devices[ip]
            lo, hi, step, _ = _range(d)
            # Saved preset percentages use the advertised range, clamped to the current maximum.
            requested = lo + (d["volume_range"]["max"] - lo) * volume / 100
            ticks = min(
                round((min(hi, requested) - lo) / step), math.floor((hi - lo) / step)
            )
            target = round(lo + ticks * step, 10)
            _write(controller, ip, "main/setVolume", {"volume": target})
            _confirm_status(controller, ip, power="on", volume=target)
        if source and fresh.devices[ip]["status"].get("input") != source:
            _write(controller, ip, "main/setInput", {"input": source})
            _confirm_status(controller, ip, power="on", input=source)
    fresh = _confirm_groups(controller, {}, ids)
    if {ip for ip in fresh.devices if fresh.powered(ip)} != selected or any(
        source and fresh.devices[ip]["status"].get("input") != source
        for ip, source, _ in plan.rooms
    ):
        raise Error("MusicCast-topologie niet bevestigd.")
    expected: dict[str, set[str]] = {}
    if plan.linked:
        leader = plan.rooms[0][0]
        peers = [ip for ip, _, _ in plan.rooms[1:]]
        gid = uuid.uuid4().hex.upper()
        for ip in peers:
            _write(
                controller,
                ip,
                "dist/setClientInfo",
                body={
                    "group_id": gid,
                    "zone": ["main"],
                    "server_ip_address": leader,
                },
            )
        _write(
            controller,
            leader,
            "dist/setServerInfo",
            body={
                "group_id": gid,
                "zone": "main",
                "type": "add",
                "client_list": peers,
            },
        )
        _write(controller, leader, "dist/startDistribution", {"num": 0})
        expected = {leader: set(peers)}
        ids.update(dict.fromkeys([leader, *peers], gid))
    final = _confirm_groups(controller, expected, ids)
    if {ip for ip in final.devices if final.powered(ip)} != selected or any(
        source and final.devices[ip]["status"].get("input") != source
        for ip, source, _ in plan.rooms
    ):
        raise Error("MusicCast-topologie niet bevestigd.")
    if plan.linked:
        leader = plan.rooms[0][0]
        _identity(controller, leader)
        controller.name_group(leader, sorted(expected[leader]), plan.name)


def dashboard_power(
    controller: GroupController,
    observed: object,
    preferred: Preset | None,
) -> str:
    house = _house(controller, refresh_features=True)
    if (
        not isinstance(observed, str)
        or dashboard_context(controller, context(list(house.devices.values())))
        != observed
    ):
        raise Error("Spelerstatus gewijzigd; probeer opnieuw.")
    if not house.devices:
        raise Error(INVALID)
    if not any(house.powered(ip) for ip in house.devices):
        _resume(controller, house, _plan(controller, house))
        return "Luisterselectie hervat."
    selection = _capture(controller, house, preferred)
    vinyl = _vinyl_scope(controller, house)
    if vinyl:
        if any("power" not in house.devices[ip]["functions"] for ip in vinyl):
            raise Error("Stroomregeling niet beschikbaar.")
        for ip in reversed(vinyl):
            _write(controller, ip, "main/setPower", {"power": "standby"})
            _confirm_status(controller, ip, power="standby")
    else:
        leader = house.active_leader()
        if not leader:
            raise Error(INVALID)
        _switch_off(controller, house, leader)
    final = _house(controller)
    if vinyl and (
        final.groups != house.groups
        or any(final.group_id(ip) != house.group_id(ip) for ip in house.devices)
    ):
        raise Error("MusicCast-topologie niet bevestigd.")
    if any(final.powered(ip) for ip in final.devices):
        raise Error("MusicCast-topologie niet bevestigd.")
    _remember(controller, selection)
    return "Alle apparaten in standby."
