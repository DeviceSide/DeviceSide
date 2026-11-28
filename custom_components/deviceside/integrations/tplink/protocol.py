"""The calls the TP-Link adapters send: switch the device, clear its countdown, add one, then read back.

Every call goes through python-kasa's public `device.protocol.query`, which takes the raw request: IOT's dict of
namespace, command and argument (an outlet's adds `{"context": {"child_ids": [id]}}` here, as python-kasa's own helper
does), SMART's dict of method and params (a SMART child's protocol wraps `control_child` itself). Neither `kasa` nor
`homeassistant.components.tplink` is imported (classes.py).

The calls, their order and their limits are in docs/integrations/tplink/internals.md, from the KP115 probe (IOT) and the
`tapo` library (SMART): the switch goes first, because on IOT an off cancels a running rule and an on to a device
already on leaves it; the clear always runs, because a spent rule blocks the next add with -10.
"""

import asyncio
import logging
import weakref
from dataclasses import dataclass
from typing import Any

from .addressing import device_for, parent_coordinator
from .classes import IOT_STRIP_OUTLET, classify, family
from ...core.adapter import Adapter
from ...core.models import EntityResult, Status, Target
from ...core.readback import read_back
from ...core.runtime import get_runtime
from ...core.scope import DurationLimits

_LOGGER = logging.getLogger(__name__)

# The countdown's range, in whole seconds. IOT's is the KP115's probe (86400 s accepted, 86401 s -3 "invalid argument",
# 0 s stored disabled and never fires, so never sent); SMART's 24 h is the `tapo` library's cap, the Tapo app's maximum.
TIMER_LIMITS = DurationLimits(min_s=1, max_s=86400, step_s=1)

# The rule's name on IOT, which the device stores and the Kasa app shows.
_RULE_NAME = "deviceside"

_LOCKS_KEY = "tplink_target_locks"

# What a failed clear or add leaves: the switch already made, no timer running. The adapters' consequence says it
# in place of the shared COMMAND one, "so HA may show the old values".
TIMER_FAILED_CONSEQUENCE = "so the device may be switched with no timer running"


class DeviceError(Exception):
    """The device answered a call with an error code, which python-kasa's raw IOT path leaves in the reply."""


@dataclass(frozen=True, slots=True)
class Rule:
    """A running countdown: its delay as added, the seconds left and whether it turns the device on."""

    delay_s: int
    remain_s: int
    turns_on: bool


@dataclass(frozen=True, slots=True)
class Held:
    """What the device reports: its state (None when it gave none) and its running countdowns."""

    on: bool | None
    rules: tuple[Rule, ...]


def target_lock(hass: Any, target: Target) -> asyncio.Lock:
    """One lock per target, passed to gather() as its `hold`, so the switch, clear and add of one call stay together
    and are taken before a concurrency slot: another call's clear can't land between this call's clear and add, which
    the device would answer with -10, and a call waiting on a busy device holds no slot another device could use."""
    # Weak values: a lock lives while a call holds or awaits it, so two concurrent calls share one and an idle
    # target's is dropped, with no growth over the entities ever targeted.
    locks = get_runtime(hass).integration_state.setdefault(_LOCKS_KEY, weakref.WeakValueDictionary())
    lock = locks.get(target.entity_id)
    if lock is None:
        lock = locks[target.entity_id] = asyncio.Lock()
    return lock


def _whole(value: Any) -> int | None:
    return int(value) if isinstance(value, int | float) and not isinstance(value, bool) else None


async def _iot_query(device: Any, *calls: tuple[str, str, dict]) -> list[dict]:
    """One IOT request of `calls` (namespace, command, argument), each reply checked for an error code."""
    request: dict[str, Any] = {}
    for namespace, command, argument in calls:
        request.setdefault(namespace, {})[command] = argument
    if classify(device) == IOT_STRIP_OUTLET:
        request = {"context": {"child_ids": [device.child_id]}, **request}
    reply = await device.protocol.query(request)
    found = []
    for namespace, command, _ in calls:
        part = (reply.get(namespace) or {}).get(command)
        if not isinstance(part, dict):
            raise DeviceError(f"{namespace}.{command}: no reply")
        if part.get("err_code"):
            raise DeviceError(f"{namespace}.{command}: error {part['err_code']} {part.get('err_msg', '')}".rstrip())
        found.append(part)
    return found


async def _smart_query(device: Any, *calls: tuple[str, dict | None]) -> list[Any]:
    """One SMART request of `calls` (method, params). A single request raises the device's error; in a multi-request
    python-kasa swallows it and returns the SmartErrorCode as that method's result, so a caller checks its type."""
    reply = await device.protocol.query(dict(calls))
    return [reply.get(method) for method, _ in calls]


def _log(target: Target, call: str, params: Any) -> None:
    _LOGGER.debug("%s: sending %s %s", target.reported_id, call, params)


async def _send(target: Target, device: Any, on: bool, delay_s: int) -> None:
    """Switch to `on`, clear the rules, add the countdown that switches back after `delay_s`; an error propagates."""
    if family(device) == "iot":
        for namespace, command, argument in (
            ("system", "set_relay_state", {"state": int(on)}),
            ("count_down", "delete_all_rules", {}),
            ("count_down", "add_rule", {"enable": 1, "delay": delay_s, "act": int(on is False), "name": _RULE_NAME}),
        ):
            _log(target, f"{namespace}.{command}", argument)
            await _iot_query(device, (namespace, command, argument))
        return
    for method, params in (
        ("set_device_info", {"device_on": on}),
        ("remove_countdown_rules", {"remove_all": True}),
        ("add_countdown_rule", {"enable": True, "delay": delay_s, "desired_states": {"on": not on}}),
    ):
        _log(target, method, params)
        await _smart_query(device, (method, params))


def _iot_held(device: Any, rules: dict, sysinfo: dict) -> Held:
    on: Any = sysinfo.get("relay_state")
    if classify(device) == IOT_STRIP_OUTLET:
        on = next(
            (child.get("state") for child in sysinfo.get("children", []) if child.get("id") == device.child_id), None
        )
    running = []
    for rule in rules.get("rule_list", []):
        if rule.get("enable") == 1 and (delay := _whole(rule.get("delay"))) is not None:
            running.append(Rule(delay, _whole(rule.get("remain")) or 0, rule.get("act") == 1))
    return Held(None if on is None else bool(on), tuple(running))


def _smart_held(info: dict, rules: dict) -> Held:
    on = info.get("device_on")
    running = []
    for rule in rules.get("rule_list", []):
        desired = (rule.get("desired_states") or {}).get("on")
        if (
            rule.get("enable") is True
            and (delay := _whole(rule.get("delay"))) is not None
            and isinstance(desired, bool)
        ):
            running.append(Rule(delay, _whole(rule.get("remain")) or 0, desired))
    return Held(on if isinstance(on, bool) else None, tuple(running))


async def read_held(target: Target) -> Held:
    """The device's state and running countdowns, in one request; an error propagates."""
    device = device_for(target)
    _log(target, "read", "countdown rules and state")
    if family(device) == "iot":
        rules, sysinfo = await _iot_query(device, ("count_down", "get_rules", {}), ("system", "get_sysinfo", {}))
        return _iot_held(device, rules, sysinfo)
    # A P110 answers -1008 to `params: null` (`tapo`: tapo_request.rs, EmptyObjectParams, sends {}), and python-kasa
    # drops empty params from a request, so {} would go out omitted. {"start_index": 0} is what python-kasa's own
    # fixture dumper sends (devtools/helpers/smartrequests.py, GetRulesParams) and survives that strip.
    info, rules = await _smart_query(device, ("get_device_info", None), ("get_countdown_rules", {"start_index": 0}))
    for method, part in (("get_device_info", info), ("get_countdown_rules", rules)):
        if not isinstance(part, dict):
            # A multi-request returns the device's error code as the result, not an exception.
            raise DeviceError(f"{method}: error {part}" if part is not None else f"{method}: no reply")
    return _smart_held(info, rules)


async def set_with_timer(adapter: Adapter, target: Target, on: bool, duration_s: float) -> EntityResult:
    """Switch the device to `on`, then run its own countdown for `duration_s` that switches it back, and confirm it by
    reading both back: the state is the one asked for and a running rule has the delay sent and turns it the other way.
    A read that shows less reports SENT, timer_not_reported; a device error raises, so gather() reports it rejected.

    HA's state is refreshed afterwards, whatever came of the call: the switch may have happened, and core polls only
    every 5 s."""
    device = device_for(target)
    delay_s = int(duration_s)

    def judge(held: Held) -> EntityResult:
        if held.on is on and Rule(delay_s, 0, not on) in {Rule(r.delay_s, 0, r.turns_on) for r in held.rules}:
            return adapter.result(target, Status.CONFIRMED)
        return adapter.result(target, Status.SENT, detail="timer_not_reported")

    try:
        await _send(target, device, on, delay_s)
        return await read_back(adapter, target, read_held, judge)
    finally:
        if (coordinator := parent_coordinator(target)) is not None:
            await coordinator.async_request_refresh()
