"""TP-Link get_attributes: the running countdown as the shared timer row, from one read of the rules and the state."""

from datetime import UTC, datetime, timedelta
from unittest.mock import call as query_call

import pytest
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from custom_components.deviceside.core.scope import Level
from custom_components.deviceside.integrations.tplink.classes import TIMER_CAPABILITIES
from custom_components.deviceside.integrations.tplink.get_attributes import TpLinkGetAttributes

from .conftest import call
from ...conftest import allow_labs, refusal
from ...fixtures.tplink import DeviceType, iot_outlet_rig, iot_rig, smart_rig

pytestmark = pytest.mark.usefixtures("setup_production")

NOW = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)
CONFIRMED = {"status": "confirmed", "integration": "tplink"}


@pytest.fixture(autouse=True)
def frozen_now(monkeypatch):
    monkeypatch.setattr(dt_util, "utcnow", lambda: NOW)


def timer(turns: str, remaining_s: float) -> dict:
    return {"turns": turns, "ends_at": (NOW + timedelta(seconds=remaining_s)).isoformat(), "remaining_s": remaining_s}


def iot_rule(enable: int, act: int, remain: int) -> dict:
    return {"id": "R1", "name": "t", "enable": enable, "delay": 60, "act": act, "remain": remain}


def smart_rule(enable: bool, turns_on: bool, remain: int) -> dict:
    return {"id": "C1", "enable": enable, "delay": 60, "desired_states": {"on": turns_on}, "remain": remain}


def read_calls(rig) -> list:
    return rig.query.await_args_list


IOT_READ = {"count_down": {"get_rules": {}}, "system": {"get_sysinfo": {}}}
SMART_READ = {"get_device_info": None, "get_countdown_rules": {"start_index": 0}}


@pytest.mark.parametrize(("act", "turns"), [(0, "off"), (1, "on")])
async def test_iot_plug_reports_the_running_rule(hass, act, turns):
    rig = iot_rig(hass, rules=[iot_rule(1, act, 42)])

    response = await call(hass, "get_attributes", {"entity_id": "switch.plug"})

    assert response == {"switch.plug": {"timer": timer(turns, 42.0)}}
    assert read_calls(rig) == [query_call(IOT_READ)]


async def test_iot_plug_with_a_spent_rule_has_no_timer(hass):
    iot_rig(hass, rules=[iot_rule(0, 0, 0)])

    assert await call(hass, "get_attributes", {"entity_id": "switch.plug"}) == {"switch.plug": {}}


async def test_iot_plug_with_no_rule_has_no_timer(hass):
    iot_rig(hass)

    assert await call(hass, "get_attributes", {"entity_id": "switch.plug"}) == {"switch.plug": {}}


async def test_iot_outlet_reads_with_its_child_id(hass):
    allow_labs(hass)
    child_id = "8006A1B2C3D4E5F60718293A4B5C6D7E8F90123401"
    rig = iot_outlet_rig(hass, child_id=child_id)
    rig.wire.rules[child_id].append(iot_rule(1, 0, 30))

    response = await call(hass, "get_attributes", {"entity_id": "switch.outlet"})

    assert response == {"switch.outlet": {"timer": timer("off", 30.0)}}
    assert read_calls(rig) == [query_call({"context": {"child_ids": [child_id]}, **IOT_READ})]


async def test_iot_outlet_without_a_rule_has_no_timer(hass):
    allow_labs(hass)
    iot_outlet_rig(hass)

    assert await call(hass, "get_attributes", {"entity_id": "switch.outlet"}) == {"switch.outlet": {}}


@pytest.mark.parametrize(("turns_on", "turns"), [(False, "off"), (True, "on")])
async def test_smart_plug_reports_the_running_rule(hass, turns_on, turns):
    allow_labs(hass)
    rig = smart_rig(hass, rules=[smart_rule(True, turns_on, 42)])

    response = await call(hass, "get_attributes", {"entity_id": "switch.plug"})

    assert response == {"switch.plug": {"timer": timer(turns, 42.0)}}
    assert read_calls(rig) == [query_call(SMART_READ)]


@pytest.mark.parametrize(
    ("entity_id", "device_type", "parent_type"),
    [
        ("switch.plug", DeviceType.Plug, DeviceType.Strip),
        ("switch.plug", DeviceType.Plug, DeviceType.Hub),
        ("light.bulb", DeviceType.Bulb, None),
        ("light.bulb", DeviceType.Dimmer, DeviceType.WallSwitch),
    ],
)
async def test_smart_children_and_lights_read_their_own_protocol(hass, entity_id, device_type, parent_type):
    allow_labs(hass)
    rig = smart_rig(hass, entity_id, device_type, parent_type, rules=[smart_rule(True, False, 9)])

    response = await call(hass, "get_attributes", {"entity_id": entity_id})

    assert response == {entity_id: {"timer": timer("off", 9.0)}}
    assert read_calls(rig) == [query_call(SMART_READ)]


async def test_smart_with_a_spent_rule_has_no_timer(hass):
    allow_labs(hass)
    smart_rig(hass, rules=[smart_rule(False, False, 0)])

    assert await call(hass, "get_attributes", {"entity_id": "switch.plug"}) == {"switch.plug": {}}


async def test_smart_with_no_rule_has_no_timer(hass):
    allow_labs(hass)
    smart_rig(hass)

    assert await call(hass, "get_attributes", {"entity_id": "switch.plug"}) == {"switch.plug": {}}


async def test_a_timer_set_by_turn_on_for_reads_back(hass):
    rig = iot_rig(hass)
    await call(hass, "turn_on_for", {"entity_id": "switch.plug", "duration": 90})

    response = await call(hass, "get_attributes", {"entity_id": "switch.plug"})

    assert response == {"switch.plug": {"timer": timer("off", 90.0)}}
    assert rig.refresh.await_count == 1  # a read refreshes nothing


@pytest.mark.parametrize("entity_id", ["switch.outlet", "switch.smart", "light.bulb"])
async def test_labs_off_an_outlet_a_smart_plug_and_a_smart_light_refuse(hass, entity_id):
    rigs = {
        "switch.outlet": lambda: iot_outlet_rig(hass),
        "switch.smart": lambda: smart_rig(hass, "switch.smart"),
        "light.bulb": lambda: smart_rig(hass, "light.bulb", DeviceType.Bulb),
    }
    rig = rigs[entity_id]()

    assert await refusal(hass, "get_attributes", {"entity_id": entity_id}) == "labs_off"
    assert not rig.query.await_args_list


async def test_labs_off_the_iot_plug_reads(hass):
    iot_rig(hass, rules=[iot_rule(1, 0, 5)])

    response = await call(hass, "get_attributes", {"entity_id": "switch.plug"})

    assert response == {"switch.plug": {"timer": timer("off", 5.0)}}


async def test_an_iot_light_is_not_built_with_labs_on_or_off(hass):
    rig = iot_rig(hass, "light.bulb", DeviceType.Bulb)
    for labs in (False, True):
        allow_labs(hass, labs)
        assert await refusal(hass, "get_attributes", {"entity_id": "light.bulb"}) == "not_built"
    assert not rig.query.await_args_list


async def test_a_read_error_raises(hass):
    rig = iot_rig(hass)
    rig.query.side_effect = ConnectionError("gone")

    with pytest.raises(HomeAssistantError) as raised:
        await call(hass, "get_attributes", {"entity_id": "switch.plug"})

    assert raised.value.translation_key == "targets_failed"
    assert raised.value.translation_placeholders == {"summary": "switch.plug: error"}


async def test_a_smart_error_code_raises(hass):
    allow_labs(hass)
    rig = smart_rig(hass)
    wire = rig.wire

    def reply(request: dict) -> dict:
        found = wire(request)
        found["get_countdown_rules"] = -1008
        return found

    rig.query.side_effect = reply

    with pytest.raises(HomeAssistantError) as raised:
        await call(hass, "get_attributes", {"entity_id": "switch.plug"})

    assert raised.value.translation_key == "targets_failed"


def test_the_scope_is_the_timer_actions():
    scope = TpLinkGetAttributes.scope
    assert scope.level("switch", ("iot_plug",)) is Level.VERIFIED
    assert scope.level("switch", ("smart_plug",)) is Level.LABS
    assert scope.level("light", ("smart_light",)) is Level.LABS
    assert not scope.not_built
    assert scope.capabilities == TIMER_CAPABILITIES
