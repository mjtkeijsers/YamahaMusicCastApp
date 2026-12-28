"""Verified slider writes: bounded track taps and deliberate thumb drags."""

import math
import time
from dataclasses import dataclass

from .groups import GroupController
from .player_power import _confirm_status, _identity, _range, _write
from .types import Error, JsonObject

INTERVAL = 0.2
FRACTION = 0.05


@dataclass
class Step:
    ip: str
    identity: str
    current: float
    next_value: float
    source: str


def _number(value: object) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def _prepare(controller: GroupController, request: JsonObject, *, drag: bool) -> Step:
    ip = controller.known(request["ip"])
    identity = controller.cfg["devices"][ip].get("device_id")
    if not identity or identity != request.get("device_id"):
        raise Error("Apparaat-ID gewijzigd; zoek apparaten opnieuw.")
    _identity(controller, ip)
    if ip not in controller.meta:
        controller.meta[ip] = controller.probe(ip)
    d = controller.meta[ip].copy()
    if d.get("device_id") != identity:
        raise Error("Apparaat-ID gewijzigd; zoek apparaten opnieuw.")
    status = controller.api(ip, "main/getStatus")
    d["status"] = status
    source = status.get("input")
    if (
        status.get("power") != "on"
        or not isinstance(source, str)
        or source != request.get("source")
    ):
        raise Error("Spelerstatus gewijzigd; probeer opnieuw.")
    if not _number(request.get("value")) or not _number(request.get("expected")):
        raise Error("Volumebereik onbekend.")
    lo, hi, step, current = _range(d)
    if not math.isclose(current, request["expected"], abs_tol=1e-8, rel_tol=0):
        raise Error("Volume gewijzigd; probeer opnieuw.")

    highest = math.floor((hi - lo) / step + 1e-9)
    ticks = min(highest, max(0, round((request["value"] - lo) / step)))
    target = round(lo + ticks * step, 10)
    if drag:
        return Step(ip, identity, current, target, source)
    if math.isclose(current, target, abs_tol=1e-8, rel_tol=0):
        return Step(ip, identity, current, current, source)
    limit = (hi - lo) * FRACTION
    if target > current:
        bound = min(target, current + limit)
        ticks = math.floor((bound - lo) / step + 1e-9)
    else:
        bound = max(target, current - limit)
        ticks = math.ceil((bound - lo) / step - 1e-9)
    value = round(lo + ticks * step, 10)
    if (
        math.isclose(current, value, abs_tol=1e-8, rel_tol=0)
        or abs(value - current) > limit + 1e-8
        or not min(current, target) <= value <= max(current, target)
    ):
        raise Error("Volumestap te groot voor geleidelijke regeling.")
    return Step(ip, identity, current, value, source)


def step_volumes(
    controller: GroupController, requests: object, *, drag: bool = False
) -> JsonObject:
    """Preflight the whole batch; never sleep or retry a volume mutation."""
    if (
        not isinstance(requests, list)
        or not 1 <= len(requests) <= len(controller.cfg["devices"])
        or any(
            not isinstance(r, dict) or not isinstance(r.get("ip"), str)
            for r in requests
        )
        or len({r["ip"] for r in requests}) != len(requests)
    ):
        raise Error("Ongeldige aanvraag.")
    plans = [_prepare(controller, request, drag=drag) for request in requests]
    result = []
    for plan in plans:
        value = plan.current
        previous = controller.volume_step_times.get(plan.identity)
        if plan.next_value != value and (
            drag or previous is None or time.monotonic() - previous >= INTERVAL
        ):
            # The batch may have taken time to prepare. Never overwrite a
            # physical or third-party change that occurred in the meantime.
            _identity(controller, plan.ip)
            live = controller.api(plan.ip, "main/getStatus")
            if (
                live.get("power") != "on"
                or live.get("input") != plan.source
                or live.get("volume") != plan.current
            ):
                raise Error("Volume gewijzigd; probeer opnieuw.")
            d = controller.meta[plan.ip].copy()
            d["status"] = live
            lo, hi, _, _ = _range(d)
            if not lo <= plan.next_value <= hi or (
                not drag
                and abs(plan.next_value - plan.current) > (hi - lo) * FRACTION + 1e-8
            ):
                raise Error("Volume gewijzigd; probeer opnieuw.")
            try:
                _write(
                    controller, plan.ip, "main/setVolume", {"volume": plan.next_value}
                )
            finally:
                # A failed response can still mean that the player applied the command.
                controller.volume_step_times[plan.identity] = time.monotonic()
            value = _confirm_status(
                controller,
                plan.ip,
                power="on",
                input=plan.source,
                volume=plan.next_value,
                attempts=3,
            )["volume"]
        # Every request is complete after one confirmed write (or no-op).
        # In particular the old dev2 tap browser must not continue its ramp.
        result.append({"ip": plan.ip, "volume": value, "done": True})
    return {"rooms": result}


def legacy_volume_step(controller: GroupController, ip: str, target: object) -> None:
    """Old cached browsers cannot issue an unprotected jump during an upgrade."""
    controller.known(ip)
    _identity(controller, ip)
    d = controller.ready(ip)
    step_volumes(
        controller,
        [
            {
                "ip": ip,
                "device_id": d.get("device_id"),
                "value": target,
                "expected": d["status"].get("volume"),
                "source": d["status"].get("input"),
            }
        ],
    )
