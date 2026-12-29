"""Verified, explicit dashboard power transitions (no automatic write retries)."""

import hashlib
import json
import math
import time
import uuid
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from .devices import clients
from .groups import GroupController
from .types import ZERO, Error, JsonObject


def context(devices: list[JsonObject]) -> str | None:
    """Bind the user's power action to the observed identity, power and membership."""
    rows = []
    for d in devices:
        if not d.get("online") or "dist" not in d:
            return None
        dist = d["dist"]
        try:
            peers = sorted(set(clients(dist)) - {d["ip"]})
        except (Error, TypeError, AttributeError):
            return None
        rows.append(
            [
                d["ip"],
                d.get("device_id"),
                d["status"].get("power"),
                d["status"].get("input") if d["status"].get("power") == "on" else None,
                dist.get("group_id") or ZERO,
                dist.get("role"),
                peers,
            ]
        )
    return hashlib.sha256(json.dumps(sorted(rows)).encode()).hexdigest()


class AmbiguousSource(Error):
    """Several independently powered scopes; never guess which to extend or resume."""


@dataclass
class House:
    devices: dict[str, JsonObject]
    groups: dict[str, set[str]]
    dormant: set[str]

    def leader(self, ip: str) -> str:
        return next(
            (
                leader
                for leader, peers in self.groups.items()
                if ip == leader or ip in peers
            ),
            ip,
        )

    def powered(self, ip: str) -> bool:
        return self.devices[ip]["status"]["power"] == "on"

    def group_id(self, ip: str) -> str:
        return self.devices[ip]["dist"].get("group_id") or ZERO

    def active_leader(self) -> str | None:
        active = {ip for ip in self.devices if self.powered(ip)}
        if not active:
            return None
        leaders = {self.leader(ip) for ip in active}
        if len(leaders) != 1 or not self.powered(next(iter(leaders))):
            raise AmbiguousSource(
                "Meerdere actieve bronnen; gebruik eerst een luisterpreset."
            )
        return next(iter(leaders))


def _identity(controller: GroupController, ip: str) -> None:
    identity = controller.cfg["devices"][ip].get("device_id")
    if (
        not identity
        or controller.api(ip, "system/getDeviceInfo").get("device_id") != identity
    ):
        raise Error("Apparaat-ID gewijzigd; zoek apparaten opnieuw.")


def _read_house(
    controller: GroupController, *, refresh_features: bool = False
) -> dict[str, JsonObject]:
    """Verify identities and power independently of distribution consistency."""

    def read(ip: str) -> JsonObject:
        _identity(controller, ip)
        if refresh_features:
            controller.meta[ip] = controller.probe(ip)
        return controller.ready(ip)

    ips = list(controller.cfg["devices"])
    with ThreadPoolExecutor(max_workers=8) as pool:
        snapshots = list(pool.map(read, ips))
    devices = {}
    identities = set()
    for ip, d in zip(ips, snapshots, strict=True):
        if (
            not d.get("device_id")
            or d["device_id"] != controller.cfg["devices"][ip].get("device_id")
            or d["device_id"] in identities
        ):
            raise Error("Apparaat-ID gewijzigd; zoek apparaten opnieuw.")
        identities.add(d["device_id"])
        if d["status"].get("power") not in ("on", "standby"):
            raise Error("MusicCast-topologie niet bevestigd.")
        devices[ip] = d
    return devices


def _house(controller: GroupController, *, refresh_features: bool = False) -> House:
    return _validate(_read_house(controller, refresh_features=refresh_features))


class TopologyPending(Error):
    """Distribution readback is not yet a complete consistent topology."""


def _validate(devices: dict[str, JsonObject]) -> House:
    groups: dict[str, set[str]] = {}
    dormant = set()
    active = {}
    for ip, d in devices.items():
        dist = d.get("dist")
        if not isinstance(dist, dict):
            raise TopologyPending("MusicCast-topologie niet bevestigd.")
        gid = dist.get("group_id")
        if dist.get("status") in ("building", "deleting"):
            raise TopologyPending("Wacht tot de groep gereed is.")
        if gid in (None, "", ZERO):
            if set(clients(dist)) - {ip}:
                raise TopologyPending("MusicCast-topologie niet bevestigd.")
            continue
        if not isinstance(gid, str):
            raise TopologyPending("MusicCast-topologie niet bevestigd.")
        active[ip] = dist
    for ip, dist in active.items():
        gid = dist["group_id"]
        other_members = {
            peer
            for peer, info in active.items()
            if peer != ip and info["group_id"] == gid
        }
        peers = set(clients(dist)) - {ip}
        if dist.get("role") == "server":
            if not peers or peers != other_members or not peers <= devices.keys():
                raise TopologyPending("MusicCast-topologie niet bevestigd.")
            groups[ip] = peers
        elif (
            dist.get("role") == "client"
            and not clients(dist)
            and not other_members
            and not dist.get("status")
            and devices[ip]["status"]["power"] == "standby"
            and not any(
                ip in clients(d["dist"]) for peer, d in devices.items() if peer != ip
            )
        ):
            dormant.add(ip)
        elif dist.get("role") not in ("client", "none") or peers:
            raise TopologyPending("MusicCast-topologie niet bevestigd.")
    assigned = [ip for leader, peers in groups.items() for ip in (leader, *peers)]
    if len(assigned) != len(set(assigned)) or set(assigned) != set(active) - dormant:
        raise TopologyPending("MusicCast-topologie niet bevestigd.")
    return House(devices, groups, dormant)


def _write(
    controller: GroupController,
    ip: str,
    path: str,
    params: JsonObject | None = None,
    body: JsonObject | None = None,
) -> None:
    _identity(controller, ip)
    controller.api(ip, path, params, body)


def _confirm_status(
    controller: GroupController,
    ip: str,
    *,
    attempts: int = 5,
    **expected: str | float | bool,
) -> JsonObject:
    for attempt in range(attempts):
        _identity(controller, ip)
        status = controller.api(ip, "main/getStatus")
        if all(
            status.get(key) is value
            if isinstance(value, bool)
            else status.get(key) == value
            for key, value in expected.items()
        ):
            return status
        if attempt < attempts - 1:
            time.sleep(0.3)
    raise Error("Opdracht niet bevestigd: " + controller.cfg["devices"][ip]["name"])


def _wake(controller: GroupController, ip: str) -> None:
    """One wake write, bounded readback, then the native client's startup grace."""
    _write(controller, ip, "main/setPower", {"power": "on"})
    _confirm_status(controller, ip, power="on", attempts=21)
    # Yamaha can report power=on before accepting volume, input or link commands.
    time.sleep(2)


def change_mute(
    controller: GroupController, ip: str, value: object, observed_identity: object
) -> str:
    """Verify the individual player; linked followers can mute independently."""
    controller.known(ip)
    if not isinstance(value, bool):
        raise Error("Ongeldige mute-waarde.")
    if (
        not isinstance(observed_identity, str)
        or not observed_identity
        or (controller.cfg["devices"][ip].get("device_id") != observed_identity)
    ):
        raise Error("Apparaat-ID gewijzigd; zoek apparaten opnieuw.")
    _identity(controller, ip)
    controller.meta[ip] = controller.probe(ip)
    d = controller.ready(ip)
    if d.get("device_id") != observed_identity:
        raise Error("Apparaat-ID gewijzigd; zoek apparaten opnieuw.")
    if (
        d["status"].get("power") != "on"
        or "mute" not in d["functions"]
        or not isinstance(d["status"].get("mute"), bool)
    ):
        raise Error("Dempen niet beschikbaar.")
    if d["status"]["mute"] is not value:
        _write(controller, ip, "main/setMute", {"enable": str(value).lower()})
        _confirm_status(controller, ip, power="on", mute=value)
    return "Opdracht verzonden."


def _confirm_groups(
    controller: GroupController, expected: dict[str, set[str]], ids: dict[str, str]
) -> House:
    for attempt in range(5):
        try:
            house = _house(controller)
            if house.groups == expected and all(
                house.group_id(ip) == gid for ip, gid in ids.items()
            ):
                return house
        except TopologyPending:
            pass
        if attempt < 4:
            time.sleep(0.3)
    raise Error("MusicCast-topologie niet bevestigd.")


def _range(
    d: JsonObject, *, standby: bool = False
) -> tuple[float, float, float, float]:
    r, s = d["volume_range"], d["status"]
    raw = (
        r.get("min"),
        r.get("max"),
        r.get("step", 1),
        r.get("min") if standby else s.get("volume"),
        s.get("max_volume", r.get("max")),
    )
    if "volume" not in d["functions"] or not all(
        isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
        for v in raw
    ):
        raise Error("Volumebereik onbekend.")
    lo, hi, step, volume, maximum = map(float, raw)
    hi = min(hi, maximum)
    if hi <= lo or step <= 0 or volume < lo or volume > hi:
        raise Error("Volumebereik onbekend.")
    return lo, hi, step, volume


def _volume_at(d: JsonObject, percent: float) -> float:
    lo, hi, step, _ = _range(d)
    ticks = min(round((hi - lo) * percent / 100 / step), math.floor((hi - lo) / step))
    return round(lo + ticks * step, 10)


def _clear_client(controller: GroupController, ip: str) -> None:
    _write(
        controller, ip, "dist/setClientInfo", body={"group_id": "", "zone": ["main"]}
    )


def _remove(
    controller: GroupController, house: House, leader: str, peers: set[str]
) -> House:
    """Remove only the specified members, preserving the original group ID."""
    expected = house.groups.copy()
    remaining = house.groups[leader] - peers
    for peer in sorted(peers):
        _clear_client(controller, peer)
    if remaining:
        _write(
            controller,
            leader,
            "dist/setServerInfo",
            body={
                "group_id": house.group_id(leader),
                "zone": "main",
                "type": "remove",
                "client_list": sorted(peers),
            },
        )
        _write(
            controller,
            leader,
            "dist/startDistribution",
            {"num": sum(map(len, house.groups.values()))},
        )
        expected[leader] = remaining
    else:
        _write(controller, leader, "dist/setServerInfo", body={"group_id": ""})
        del expected[leader]
    ids = {ip: house.group_id(ip) for ip in house.devices}
    ids.update(dict.fromkeys(peers, ZERO))
    if not remaining:
        ids[leader] = ZERO
    confirmed = _confirm_groups(controller, expected, ids)
    _identity(controller, leader)
    controller.name_group(leader, sorted(remaining))
    return confirmed


def _player_batch(
    ips: Iterable[str], operation: Callable[[str], None]
) -> list[tuple[str, Error]]:
    """One operation per independent player; join every worker before returning.

    The request owns the controller lock. Workers never acquire it or mutate
    configuration or distribution. Keep the error order deterministic and do
    not retry writes (including failed/timeout writes).
    """
    targets = list(dict.fromkeys(ips))
    if not targets:
        return []
    errors = []
    with ThreadPoolExecutor(max_workers=min(8, len(targets))) as pool:
        futures = [(ip, pool.submit(operation, ip)) for ip in targets]
        for ip, future in futures:
            try:
                future.result()
            except Error as exc:
                errors.append((ip, exc))
    return errors


def _batch_error(house: House, errors: list[tuple[str, Error]]) -> str:
    return "; ".join(f"{house.devices[ip]['name']}: {exc}" for ip, exc in errors)


def _standby_rooms(
    controller: GroupController,
    house: House,
    targets: Iterable[str],
    first: str | None = None,
) -> list[tuple[str, Error]]:
    """Standby a verified scope, prioritizing the leader, even on partial failure."""
    targets = list(dict.fromkeys(targets))

    def stop(ip: str) -> None:
        if house.powered(ip):
            _write(controller, ip, "main/setPower", {"power": "standby"})
        _confirm_status(controller, ip, power="standby")

    errors = []
    if first in targets:
        try:
            stop(first)
        except Error as exc:
            errors.append((first, exc))
        targets.remove(first)
    return errors + _player_batch(targets, stop)


def _switch_off(controller: GroupController, house: House, ip: str) -> House:
    leader = house.leader(ip)
    peers = house.groups.get(ip, set())
    targets = [*sorted(peers), ip]
    if any("power" not in house.devices[target]["functions"] for target in targets):
        raise Error("Stroomregeling niet beschikbaar.")
    detached = house
    if leader in house.groups:
        detached = _remove(controller, house, leader, peers if leader == ip else {ip})
    errors = _standby_rooms(controller, detached, targets, first=ip)
    if errors:
        raise Error("Opdracht niet bevestigd: " + _batch_error(detached, errors))
    final = _confirm_groups(
        controller,
        detached.groups,
        {ip: detached.group_id(ip) for ip in detached.devices},
    )
    if any(final.powered(target) for target in targets):
        raise Error("MusicCast-topologie niet bevestigd.")
    return final


def _verify_wake(house: House, current: House, ip: str) -> None:
    if not current.powered(ip) or any(
        current.powered(other) != house.powered(other)
        or (
            current.powered(other)
            and current.devices[other]["status"].get("input")
            != house.devices[other]["status"].get("input")
        )
        for other in house.devices
        if other != ip
    ):
        raise Error("MusicCast-topologie niet bevestigd.")


def _switch_on(controller: GroupController, house: House, ip: str) -> None:
    leader = house.active_leader()
    d = house.devices[ip]
    _range(d, standby=True)
    if leader:
        source = house.devices[leader]["status"].get("input")
        if (
            not source
            or source in ("airplay", "mc_link")
            or not house.devices[leader]["link_server"]
            or "mc_link" not in d["inputs"]
            or house.leader(ip) not in (ip, leader)
            or ip in house.groups
            or len(house.groups.get(leader, set()) | {ip}) > 9
        ):
            raise Error("Automatisch koppelen niet beschikbaar.")
        _range(house.devices[leader])
    detached = house
    if ip in house.dormant:
        _clear_client(controller, ip)
        ids = {other: house.group_id(other) for other in house.devices}
        ids[ip] = ZERO
        detached = _confirm_groups(controller, house.groups, ids)
    if not leader and house.leader(ip) in house.groups:
        old_leader = house.leader(ip)
        detached = _remove(controller, house, old_leader, house.groups[old_leader])
    _wake(controller, ip)
    expected = detached.groups
    ids = {other: detached.group_id(other) for other in detached.devices}
    current = _confirm_groups(controller, expected, ids)
    _verify_wake(house, current, ip)
    percent = 25.0
    if leader:
        lo, hi, _, volume = _range(current.devices[leader])
        percent = 100 * (volume - lo) / (hi - lo)
    volume = _volume_at(current.devices[ip], percent)
    if current.devices[ip]["status"].get("volume") != volume:
        _write(controller, ip, "main/setVolume", {"volume": volume})
    _confirm_status(controller, ip, power="on", volume=volume)
    # Check again after the volume readback, before any distribution mutation.
    current = _confirm_groups(controller, expected, ids)
    _verify_wake(house, current, ip)
    if leader and ip not in expected.get(leader, set()):
        existing = expected.get(leader, set())
        gid = current.group_id(leader) if existing else uuid.uuid4().hex.upper()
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
                "client_list": [ip],
            },
        )
        _write(
            controller,
            leader,
            "dist/startDistribution",
            {"num": sum(map(len, expected.values()))},
        )
        expected = {**expected, leader: existing | {ip}}
        ids.update({ip: gid, leader: gid})
        final = _confirm_groups(controller, expected, ids)
        if not final.powered(leader) or not final.powered(ip):
            raise Error("MusicCast-topologie niet bevestigd.")
        _identity(controller, leader)
        controller.name_group(leader, sorted(expected[leader]))
    _confirm_status(controller, ip, power="on")


def change_power(
    controller: GroupController,
    ip: str,
    value: object,
    observed: object,
    on_standby: Callable[[House, str], None] | None = None,
) -> str:
    """Preflight before any write. The HTTP handler serializes house mutations."""
    controller.known(ip)
    if value not in ("on", "standby"):
        raise Error("Ongeldige stroomstatus.")
    house = _house(controller, refresh_features=True)
    if (
        not isinstance(observed, str)
        or context(list(house.devices.values())) != observed
    ):
        raise Error("Spelerstatus gewijzigd; probeer opnieuw.")
    if "power" not in house.devices[ip]["functions"]:
        raise Error("Stroomregeling niet beschikbaar.")
    if house.powered(ip) == (value == "on"):
        raise Error("Spelerstatus gewijzigd; probeer opnieuw.")
    if value == "on":
        _switch_on(controller, house, ip)
    else:
        _switch_off(controller, house, ip)
        if on_standby is not None:
            on_standby(house, ip)
    return "Opdracht verzonden."
