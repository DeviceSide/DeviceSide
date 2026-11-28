"""Fabricate TP-Link entities the way the core tplink integration registers them, with python-kasa device objects faked.

python-kasa stays out of the test environment: the integration must load without it. DeviceSide reads a device's class
from its `device_type` name and the `kasa` package its class is defined in (integrations/tplink/classes.py), so each
fake sets its `__module__` to where python-kasa defines the real one.
"""

from dataclasses import dataclass
from enum import Enum
from types import SimpleNamespace
from unittest.mock import AsyncMock

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

MAC = "AA:BB:CC:DD:EE:FF"
# A SMART device's id is 40 hex characters. python-kasa's IOT device_id is the device's mac, except a strip socket's,
# "<mac>_<child_id>" (kasa/iot/iotdevice.py, kasa/iot/iotstrip.py IotStripPlug.device_id); a socket's child id is the
# strip's deviceId and two digits, which core's legacy_device_id shortens the socket's device_id to.
SMART_ID = "80228C0A1B2C3D4E5F60718293A4B5C6D7E8F901"
IOT_ID = "8006A1B2C3D4E5F60718293A4B5C6D7E8F901234"


class DeviceType(Enum):
    """The names of python-kasa's DeviceType (kasa/device_type.py) the rules read; DeviceSide reads `.name`."""

    Plug = "plug"
    WallSwitch = "wallswitch"
    Strip = "strip"
    StripSocket = "stripsocket"
    Bulb = "bulb"
    Dimmer = "dimmer"
    LightStrip = "lightstrip"
    Hub = "hub"
    Fan = "fan"


class Protocol:
    """Stands in for python-kasa's device protocol: `query` is the one method DeviceSide calls, a method on the class
    (the wire boundary tests/integrations/tplink/wire.py wraps) that awaits the test's mock, so a test sets
    `side_effect` and reads the calls there."""

    def __init__(self, query: AsyncMock) -> None:
        self.mock = query

    async def query(self, request: dict | str, retry_count: int = 3) -> dict:
        return await self.mock(request)


class Device:
    """The attributes of python-kasa's Device that DeviceSide reads."""

    def __init__(self, device_type: DeviceType, device_id: str, query: AsyncMock, parent: Device | None = None):
        self.device_type = device_type
        self.device_id = device_id
        self.mac = MAC
        self.parent = parent
        self.child_id = ""
        self.children: list[Device] = []
        self.protocol = Protocol(query)
        if parent is not None:
            parent.children.append(self)


# python-kasa defines IOT devices under kasa.iot and SMART ones (children included) under kasa.smart.
class IotDevice(Device):
    __module__ = "kasa.iot.iotdevice"


class SmartDevice(Device):
    __module__ = "kasa.smart.smartdevice"


def iot_device(device_type: DeviceType, query: AsyncMock, device_id: str = "", parent: Device | None = None) -> Device:
    return IotDevice(device_type, device_id or MAC, query, parent)


def iot_outlet(query: AsyncMock, parent: Device, child_id: str = f"{IOT_ID}00") -> Device:
    """A strip socket (python-kasa's IotStripPlug): its device_id is `<mac>_<child_id>`, and it sends through the
    strip's protocol with its child id as context."""
    outlet = IotDevice(DeviceType.StripSocket, f"{parent.mac}_{child_id}", query, parent)
    outlet.child_id = child_id
    return outlet


def smart_device(
    device_type: DeviceType, query: AsyncMock, device_id: str = SMART_ID, parent: Device | None = None
) -> Device:
    return SmartDevice(device_type, device_id, query, parent)


def tplink_entry(hass: HomeAssistant, device: Device, loaded: bool = True) -> tuple[MockConfigEntry, AsyncMock]:
    """A config entry whose runtime_data.parent_coordinator holds `device`; also the refresh mock. `loaded` False gives
    an entry whose setup hasn't run (no runtime_data)."""
    refresh = AsyncMock()
    entry = MockConfigEntry(domain="tplink", unique_id=device.mac)
    entry.add_to_hass(hass)
    entry.mock_state(hass, ConfigEntryState.LOADED)
    if loaded:
        coordinator = SimpleNamespace(device=device, async_request_refresh=refresh)
        entry.runtime_data = SimpleNamespace(parent_coordinator=coordinator)
    return entry, refresh


def add_tplink_entity(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    entity_id: str,
    unique_id: str,
    state: str = "off",
    attributes: dict | None = None,
) -> str:
    """Register an entity under `unique_id`, the one core's tplink gives it (integrations/tplink/addressing.py)."""
    domain, object_id = entity_id.split(".")
    device = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={("tplink", unique_id)})
    er.async_get(hass).async_get_or_create(
        domain, "tplink", unique_id, suggested_object_id=object_id, config_entry=entry, device_id=device.id
    )
    hass.states.async_set(entity_id, state, attributes or {})
    return entity_id


class FakeDeviceError(Exception):
    """What python-kasa raises for a SMART error code (its DeviceError)."""


class IotWire:
    """An IOT device's `query`, as the KP115 probe shows it (docs/research/2026-11-28-tplink-kp115-probe.md): each
    command's reply carries an `err_code`; one rule at most (a second add, or one after a spent rule, is -10); a delay
    outside 1 to 86400 s is -3; an off cancels a running rule, an on leaves it. A strip outlet's requests name their
    `context.child_ids`, each outlet keeping its own state and rules."""

    def __init__(self, on: bool = False, rules: list | None = None, children: tuple[str, ...] = ()) -> None:
        self.on = {None: on, **dict.fromkeys(children, on)}
        self.rules: dict[str | None, list] = {None: list(rules or []), **{child: [] for child in children}}

    def __call__(self, request: dict) -> dict:
        child = (request.get("context", {}).get("child_ids") or [None])[0]
        return {
            namespace: {command: self._run(command, argument, child) for command, argument in commands.items()}
            for namespace, commands in request.items()
            if namespace != "context"
        }

    def _run(self, command: str, argument: dict, child: str | None) -> dict:
        rules = self.rules[child]
        if command == "set_relay_state":
            self.on[child] = bool(argument["state"])
            if not self.on[child]:
                rules[:] = [{**rule, "enable": 0, "delay": 0, "remain": 0} for rule in rules]
            return {"err_code": 0}
        if command == "delete_all_rules":
            rules.clear()
            return {"err_code": 0}
        if command == "add_rule":
            if rules:
                return {"err_code": -10, "err_msg": "table is full"}
            if not 1 <= argument["delay"] <= 86400:
                return {"err_code": -3, "err_msg": "invalid argument"}
            rules.append(
                {"id": "RULE01", "name": argument["name"], **{k: argument[k] for k in ("enable", "delay", "act")}}
            )
            rules[0]["remain"] = argument["delay"]
            return {"err_code": 0, "id": "RULE01"}
        if command == "get_rules":
            return {"err_code": 0, "rule_list": [dict(rule) for rule in rules]}
        sysinfo = {"err_code": 0, "relay_state": int(self.on[None])}
        if len(self.on) > 1:
            sysinfo["children"] = [{"id": key, "state": int(on)} for key, on in self.on.items() if key is not None]
        return sysinfo


class SmartWire:
    """A SMART device's `query`: the `tapo` library's calls and python-kasa's fixtures' shapes (research file,
    section 2). One rule at most, and the device refuses an add while one is armed; a delay over 24 h, and null params
    for the rules, are device errors."""

    def __init__(self, on: bool = False, rules: list | None = None) -> None:
        self.on = on
        self.rules = list(rules or [])

    def __call__(self, request: dict) -> dict:
        return {method: self._run(method, params) for method, params in request.items()}

    def _run(self, method: str, params: dict | None) -> dict | None:
        if method == "set_device_info":
            self.on = params["device_on"]
        elif method == "remove_countdown_rules":
            self.rules.clear()
        elif method == "add_countdown_rule":
            if any(rule["enable"] for rule in self.rules) or not 1 <= params["delay"] <= 86400:
                raise FakeDeviceError("Error code: -1901")
            self.rules.append({"id": "C1", **params, "remain": params["delay"]})
        elif method == "get_countdown_rules":
            if not params:  # python-kasa omits empty params, and a P110 answers an absent one -1008
                raise FakeDeviceError("Error code: -1008")
            return {
                "countdown_rule_max_count": 1,
                "enable": bool(self.rules),
                "rule_list": [dict(r) for r in self.rules],
            }
        elif method == "get_device_info":
            return {"device_on": self.on}
        return None


@dataclass
class Rig:
    """A fabricated TP-Link entity: the device's `query` mock (the wire), the entry's refresh mock and the fake wire."""

    query: AsyncMock
    refresh: AsyncMock
    wire: IotWire | SmartWire
    device: Device


def iot_rig(
    hass: HomeAssistant, entity_id: str = "switch.plug", device_type: DeviceType = DeviceType.Plug, **wire
) -> Rig:
    """An IOT plug (or wall switch) on its own entry, whose wire is an IotWire(**wire)."""
    fake = IotWire(**wire)
    query = AsyncMock(side_effect=fake)
    device = iot_device(device_type, query)
    entry, refresh = tplink_entry(hass, device)
    # A light's unique_id is the mac without colons (an IOT dimmer's is the legacy device id).
    unique_id = MAC.replace(":", "") if device_type is DeviceType.Bulb else MAC
    add_tplink_entity(hass, entry, entity_id, unique_id, state="on" if fake.on[None] else "off")
    return Rig(query, refresh, fake, device)


def iot_outlet_rig(hass: HomeAssistant, entity_id: str = "switch.outlet", child_id: str = f"{IOT_ID}01", **wire) -> Rig:
    """An IOT strip's outlet: the strip's query is the wire, an IotWire with the strip's two outlets as children."""
    fake = IotWire(children=(f"{IOT_ID}00", child_id), **wire)
    query = AsyncMock(side_effect=fake)
    strip = iot_device(DeviceType.Strip, query)
    outlet = iot_outlet(query, strip, child_id)
    entry, refresh = tplink_entry(hass, strip)
    add_tplink_entity(hass, entry, entity_id, child_id)
    return Rig(query, refresh, fake, outlet)


def smart_rig(
    hass: HomeAssistant,
    entity_id: str = "switch.plug",
    device_type: DeviceType = DeviceType.Plug,
    parent_type: DeviceType | None = None,
    **wire,
) -> Rig:
    """A SMART device: alone, or a child of a strip or hub of `parent_type`, whose own protocol (a SMART child's wraps
    control_child) is the wire, a SmartWire(**wire). A light's unique_id is the mac, a child's its device id."""
    fake = SmartWire(**wire)
    query = AsyncMock(side_effect=fake)
    if parent_type is None:
        device = smart_device(device_type, query)
        entry, refresh = tplink_entry(hass, device)
        unique_id = MAC.replace(":", "") if entity_id.startswith("light.") else SMART_ID
    else:
        parent = smart_device(parent_type, AsyncMock())
        device = smart_device(device_type, query, device_id="child0001", parent=parent)
        entry, refresh = tplink_entry(hass, parent)
        unique_id = "child0001"
    add_tplink_entity(hass, entry, entity_id, unique_id, state="on" if fake.on else "off")
    return Rig(query, refresh, fake, device)
