"""Verified Whole House and Resync shortcuts, with no browser-supplied peers."""

import uuid
from dataclasses import dataclass

from .groups import GroupController
from .player_power import (
    House,
    _batch_error,
    _clear_client,
    _confirm_groups,
    _house,
    _identity,
    _player_batch,
    _remove,
    _validate,
    _wake,
    _write,
    context,
)
from .preset_config import selectable_source
from .types import ZERO, Error, JsonObject


@dataclass
class GroupShortcut:
    leader: str
    peers: set[str]
    source: str
    name: str | None


def _leader_source(house: House, ip: str) -> str:
    device = house.devices[ip]
    source = device["status"].get("input")
    if not device["link_server"]:
        raise Error("Dit apparaat kan geen groepsleider zijn.")
    if (
        not isinstance(source, str)
        or not selectable_source(source)
        or source not in device["inputs"]
    ):
        raise Error("Bron niet beschikbaar: " + device["name"])
    return source


def _prepare(house: House, kind: str) -> GroupShortcut:
    leader = house.active_leader()
    if kind == "whole":
        # Explicit Whole House from idle uses the first eligible saved room.
        # Never replace an active (or ambiguous) source with some other room.
        if leader is None:
            for ip in house.devices:
                if house.leader(ip) != ip:
                    continue
                try:
                    _leader_source(house, ip)
                except Error:
                    continue
                leader = ip
                break
        if leader is None:
            raise Error("Dit apparaat kan geen groepsleider zijn.")
        peers = set(house.devices) - {leader}
        name = "Hele huis"
    else:
        if leader is None or leader not in house.groups:
            raise Error("Geen actieve groep om te synchroniseren.")
        peers = house.groups[leader]
        name = house.devices[leader]["dist"].get("group_name")
        name = name if isinstance(name, str) and name else None
    if not 1 <= len(peers) <= 9:
        raise Error("Kies minstens één andere ruimte.")
    source = _leader_source(house, leader)
    for ip in {leader} | peers:
        d = house.devices[ip]
        if ip != leader and "mc_link" not in d["inputs"]:
            raise Error("Bron niet beschikbaar: " + d["name"])
        if not house.powered(ip) and "power" not in d["functions"]:
            raise Error("Stroomregeling niet beschikbaar: " + d["name"])
    return GroupShortcut(leader, peers, source, name)


def group_shortcuts(
    controller: GroupController, devices: list[JsonObject]
) -> JsonObject:
    result: JsonObject = {"active_leader": None, "whole": None, "resync": None}
    if context(devices) is None or any(
        not d.get("device_id")
        or d["device_id"] != controller.cfg["devices"][d["ip"]].get("device_id")
        or d["status"].get("power") not in ("on", "standby")
        for d in devices
    ):
        return result
    if len({d["device_id"] for d in devices}) != len(devices):
        return result
    try:
        house = _validate({d["ip"]: d for d in devices})
        result["active_leader"] = house.active_leader()
    except (Error, KeyError, TypeError, AttributeError):
        return result
    for kind in ("whole", "resync"):
        try:
            plan = _prepare(house, kind)
            result[kind] = {
                "leader": plan.leader,
                "source": plan.source,
                "active": (
                    house.groups.get(plan.leader) == plan.peers
                    and all(house.powered(ip) for ip in {plan.leader} | plan.peers)
                ),
            }
        except Error:
            pass
    return result


def _check(house: House, active: set[str], plan: GroupShortcut) -> None:
    if {ip for ip in house.devices if house.powered(ip)} != active or (
        plan.leader in active
        and house.devices[plan.leader]["status"].get("input") != plan.source
    ):
        raise Error("Spelerstatus gewijzigd; probeer opnieuw.")


def activate_group_shortcut(
    controller: GroupController,
    kind: str,
    observed: object,
    observed_leader: object,
    observed_source: object,
) -> str:
    house = _house(controller, refresh_features=True)
    if (
        not isinstance(observed, str)
        or context(list(house.devices.values())) != observed
    ):
        raise Error("Spelerstatus gewijzigd; probeer opnieuw.")
    plan = _prepare(house, kind)
    if observed_leader != plan.leader or observed_source != plan.source:
        raise Error("Spelerstatus gewijzigd; probeer opnieuw.")
    selected = {plan.leader} | plan.peers
    active = {ip for ip in house.devices if house.powered(ip)}
    if (
        kind == "whole"
        and house.groups.get(plan.leader) == plan.peers
        and active == selected
    ):
        # The requested distribution already exists; only update the cosmetic label.
        if house.devices[plan.leader]["dist"].get("group_name") != plan.name:
            _identity(controller, plan.leader)
            controller.name_group(plan.leader, sorted(plan.peers), plan.name)
        return "MusicCast-groep bevestigd."

    # Resync detaches exactly the verified group. Whole House targets every room.
    for leader in sorted(house.groups):
        if kind == "whole" or leader == plan.leader:
            detached = {leader} | house.groups[leader]
            house = _remove(controller, house, leader, house.groups[leader])
            # Some receivers enter standby as their old distribution is cleared.
            # Only the intentionally detached targets may do so; the wake phase
            # restores them. A new active room or unrelated power change aborts.
            after = {ip for ip in house.devices if house.powered(ip)}
            if not after <= active or not (active - after) <= detached:
                raise Error("Spelerstatus gewijzigd; probeer opnieuw.")
            active = after
            _check(house, active, plan)
    ids = {ip: house.group_id(ip) for ip in house.devices}
    for ip in [plan.leader, *sorted(plan.peers)]:
        if ip in house.dormant:
            _clear_client(controller, ip)
            ids[ip] = ZERO
            house = _confirm_groups(controller, house.groups, ids)
            _check(house, active, plan)
    for batch in ([plan.leader], sorted(plan.peers)):
        house = _confirm_groups(controller, house.groups, ids)
        _check(house, active, plan)
        waking = [ip for ip in batch if ip not in active]
        for ip in waking:
            if "power" not in house.devices[ip]["functions"]:
                raise Error(
                    "Stroomregeling niet beschikbaar: " + house.devices[ip]["name"]
                )
        errors = _player_batch(waking, lambda ip: _wake(controller, ip))
        if errors:
            raise Error("Opdracht niet bevestigd: " + _batch_error(house, errors))
        active.update(waking)
        house = _confirm_groups(controller, house.groups, ids)
        _check(house, active, plan)

    # No volume, source or Spotify playback writes in either shortcut.
    gid = uuid.uuid4().hex.upper()
    peers = sorted(plan.peers)
    for ip in peers:
        _write(
            controller,
            ip,
            "dist/setClientInfo",
            body={
                "group_id": gid,
                "zone": ["main"],
                "server_ip_address": plan.leader,
            },
        )
    _write(
        controller,
        plan.leader,
        "dist/setServerInfo",
        body={
            "group_id": gid,
            "zone": "main",
            "type": "add",
            "client_list": peers,
        },
    )
    _write(
        controller,
        plan.leader,
        "dist/startDistribution",
        {
            "num": sum(1 + len(members) for members in house.groups.values()),
        },
    )
    expected = {**house.groups, plan.leader: plan.peers}
    ids.update(dict.fromkeys(selected, gid))
    fresh = _confirm_groups(controller, expected, ids)
    _check(fresh, active, plan)
    _identity(controller, plan.leader)
    controller.name_group(plan.leader, peers, plan.name)
    return "MusicCast-groep bevestigd."
