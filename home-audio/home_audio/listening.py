"""Shared verified, exclusive activation for presets, Vinyl and resume."""

import math
import uuid
from dataclasses import dataclass

from .groups import GroupController
from .player_power import (
    House,
    _batch_error,
    _clear_client,
    _confirm_groups,
    _confirm_status,
    _identity,
    _player_batch,
    _range,
    _remove,
    _standby_rooms,
    _wake,
    _write,
)
from .sources import start_spotify
from .types import ZERO, Error


@dataclass
class ListeningPlan:
    rooms: list[tuple[str, str, float | None]]
    linked: bool
    name: str | None


def activate_listening(
    controller: GroupController, house: House, plan: ListeningPlan
) -> None:
    selected = {ip for ip, _, _ in plan.rooms}
    leader = plan.rooms[0][0]
    selected_peers = {ip for ip, _, _ in plan.rooms[1:]}
    retain = (
        plan.linked
        and house.groups.get(leader) == selected_peers
        and all(house.powered(ip) for ip in selected)
    )
    for ip, device in house.devices.items():
        if house.powered(ip) != (ip in selected) and "power" not in device["functions"]:
            raise Error("Stroomregeling niet beschikbaar: " + device["name"])
    for master in sorted(house.groups):
        if not (retain and master == leader):
            house = _remove(controller, house, master, house.groups[master])
    for ip, _, _ in plan.rooms:
        if ip in house.dormant:
            _clear_client(controller, ip)
            ids = {other: house.group_id(other) for other in house.devices}
            ids[ip] = ZERO
            house = _confirm_groups(controller, house.groups, ids)
    ids = {ip: house.group_id(ip) for ip in house.devices}
    errors = _standby_rooms(
        controller, house, (ip for ip in house.devices if ip not in selected)
    )
    if errors:
        raise Error(
            "Niet alle overige ruimtes in standby: " + _batch_error(house, errors)
        )
    fresh = _confirm_groups(controller, house.groups, ids)
    active = {ip for ip in fresh.devices if fresh.powered(ip)}
    if not active <= selected:
        raise Error("Spelerstatus gewijzigd; probeer opnieuw.")

    # The leader must be ready before starting the followers. Within a batch
    # only independent per-room writes/readbacks overlap, never link commands.
    settings = {ip: (source, volume) for ip, source, volume in plan.rooms}
    for batch in ([leader], [ip for ip, _, _ in plan.rooms[1:]]):
        if not batch:
            continue

        def wake(ip: str) -> None:
            if ip not in active:
                _wake(controller, ip)
            else:
                _confirm_status(controller, ip, power="on")

        errors = _player_batch(batch, wake)
        if errors:
            raise Error("Opdracht niet bevestigd: " + _batch_error(house, errors))
        active.update(batch)
        fresh = _confirm_groups(controller, house.groups, ids)
        if {i for i in fresh.devices if fresh.powered(i)} != active:
            raise Error("Spelerstatus gewijzigd; probeer opnieuw.")

        def prepare(ip: str, snapshot: House = fresh) -> None:
            source, volume = settings[ip]
            d = snapshot.devices[ip]
            if volume is not None:
                lo, hi, step, _ = _range(d)
                # Saved preset percentages use the advertised range, clamped to the current maximum.
                requested = lo + (d["volume_range"]["max"] - lo) * volume / 100
                ticks = min(
                    round((min(hi, requested) - lo) / step),
                    math.floor((hi - lo) / step),
                )
                target = round(lo + ticks * step, 10)
                if d["status"].get("volume") != target:
                    _write(controller, ip, "main/setVolume", {"volume": target})
                _confirm_status(controller, ip, power="on", volume=target)
            if source and d["status"].get("input") != source:
                _write(controller, ip, "main/setInput", {"input": source})
                _confirm_status(controller, ip, power="on", input=source)

        errors = _player_batch(batch, prepare)
        if errors:
            raise Error("Opdracht niet bevestigd: " + _batch_error(house, errors))
        # Verify the full phase before launching the next group of operations.
        fresh = _confirm_groups(controller, house.groups, ids)
        if {i for i in fresh.devices if fresh.powered(i)} != active:
            raise Error("Spelerstatus gewijzigd; probeer opnieuw.")
        for ip in active & settings.keys():
            source, _ = settings[ip]
            if (
                (ip in batch or ip == leader)
                and source
                and fresh.devices[ip]["status"].get("input") != source
            ):
                raise Error("MusicCast-topologie niet bevestigd.")
    if {ip for ip in fresh.devices if fresh.powered(ip)} != selected or any(
        source and fresh.devices[ip]["status"].get("input") != source
        for ip, source, _ in plan.rooms
    ):
        raise Error("MusicCast-topologie niet bevestigd.")
    expected = house.groups.copy()
    if plan.linked and not retain:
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

    if plan.rooms[0][1] == "spotify":
        start_spotify(controller, final, plan.rooms[0][0])
