"""Explicit recovery from externally changed, unconfirmed distribution.

Only configured, identity-verified devices are addressed. No recovery on poll,
and no wake, source or volume writes until a clean standby baseline is proven.
"""

import hashlib
import json

from .devices import clients
from .groups import GroupController
from .player_power import (
    House,
    _clear_client,
    _confirm_groups,
    _confirm_status,
    _identity,
    _player_batch,
    _validate,
    _write,
    context,
)
from .types import ZERO, Error, JsonObject


def verified_house(devices: dict[str, JsonObject]) -> House | None:
    try:
        return _validate(devices)
    except (Error, KeyError, TypeError, AttributeError):
        return None


def dashboard_observation(
    controller: GroupController, devices: list[JsonObject]
) -> str | None:
    """Bind all-off to known identities and fresh power even if links are uncertain."""
    if (
        not devices
        or {d["ip"] for d in devices} != controller.cfg["devices"].keys()
        or len({d.get("device_id") for d in devices}) != len(devices)
        or any(
            not d.get("online")
            or not d.get("device_id")
            or d["device_id"] != controller.cfg["devices"][d["ip"]].get("device_id")
            or d["status"].get("power") not in ("on", "standby")
            for d in devices
        )
    ):
        return None
    house = verified_house({d["ip"]: d for d in devices})
    if house is not None:
        return context(devices)
    # A missing or malformed distribution response must not be needed to issue
    # an explicit all-off. Still reject a stale recovery button if power,
    # identity, source or observed membership changes before the click.
    rows = []
    for d in devices:
        dist = d.get("dist")
        membership = None
        if isinstance(dist, dict):
            try:
                peers = sorted(set(clients(dist)) - {d["ip"]})
            except (Error, TypeError, AttributeError):
                peers = dist.get("client_list")
            membership = [
                dist.get("group_id"),
                dist.get("role"),
                dist.get("status"),
                peers,
            ]
        rows.append(
            [
                d["ip"],
                d["device_id"],
                d["status"]["power"],
                d["status"].get("input") if d["status"]["power"] == "on" else None,
                membership,
            ]
        )
    return hashlib.sha256(
        json.dumps(["recovery", sorted(rows)], sort_keys=True).encode()
    ).hexdigest()


def recovery_available(devices: list[JsonObject]) -> bool:
    return all(
        d["status"]["power"] == "standby" or "power" in d["functions"] for d in devices
    )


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


def recover_standby(
    controller: GroupController, devices: dict[str, JsonObject]
) -> House:
    """Dissolve local membership and power down; confirm before starting playback."""
    if not recovery_available(list(devices.values())):
        raise Error("Stroomregeling niet beschikbaar.")
    # An unconfirmed topology is never a resumable listening selection.
    _remember(controller, None)
    errors = []
    # Prefer removing clients first. Use fresh local membership, not a guessed
    # group or a foreign server/client address from an inconsistent response.
    for ip in sorted(
        devices, key=lambda ip: (devices[ip].get("dist") or {}).get("role") == "server"
    ):
        try:
            _identity(controller, ip)
            dist = controller.api(ip, "dist/getDistributionInfo")
            gid = dist.get("group_id")
            peers = set(clients(dist)) - {ip}
            role = dist.get("role")
            if gid in (None, "", ZERO) and not peers:
                continue
            if (gid is not None and not isinstance(gid, str)) or role not in (
                "server",
                "client",
                "none",
                None,
            ):
                raise Error("MusicCast-topologie niet bevestigd.")
            if role == "server" or (role in ("none", None) and peers):
                _write(controller, ip, "dist/setServerInfo", body={"group_id": ""})
            elif not peers:
                _clear_client(controller, ip)
            else:
                raise Error("MusicCast-topologie niet bevestigd.")
        except (Error, TypeError, AttributeError) as exc:
            errors.append(f"{devices[ip]['name']}: {exc}")

    # Losing a link can itself put a player into standby. Read before writing;
    # continue shutting down other verified players even if a link clear failed.
    def stop(ip: str) -> None:
        _identity(controller, ip)
        status = controller.api(ip, "main/getStatus")
        if status.get("power") == "on":
            if "power" not in devices[ip]["functions"]:
                raise Error("Stroomregeling niet beschikbaar.")
            _write(controller, ip, "main/setPower", {"power": "standby"})
        _confirm_status(controller, ip, power="standby")

    errors.extend(
        f"{devices[ip]['name']}: {exc}" for ip, exc in _player_batch(devices, stop)
    )
    try:
        final = _confirm_groups(controller, {}, dict.fromkeys(devices, ZERO))
        if any(final.powered(ip) for ip in devices):
            raise Error("MusicCast-topologie niet bevestigd.")
    except Error as exc:
        errors.append(str(exc))
        raise Error("MusicCast-herstel niet voltooid: " + "; ".join(errors)) from None
    return final
