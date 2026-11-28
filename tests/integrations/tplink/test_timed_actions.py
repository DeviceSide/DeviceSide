"""TP-Link turn_on_for and turn_off_for (one adapter base, timed.py): the switch, the clear, the add, one read-back."""

import sys
from unittest.mock import call as query_call

import pytest
from homeassistant.exceptions import HomeAssistantError

from custom_components.deviceside.core.scope import Level
from custom_components.deviceside.integrations.tplink.classes import IOT_LIGHT, TIMER_CAPABILITIES
from custom_components.deviceside.integrations.tplink.turn_off_for import TpLinkTurnOffFor
from custom_components.deviceside.integrations.tplink.turn_on_for import TpLinkTurnOnFor

from .conftest import CONFIRMED, SENT, call
from ...conftest import allow_labs, refusal
from ...fixtures.tplink import (
    IOT_ID,
    DeviceType,
    add_tplink_entity,
    iot_device,
    iot_outlet_rig,
    iot_rig,
    smart_rig,
    tplink_entry,
)

# Set per case by the autouse fixture below, so each test states one action and runs for both.
# The countdown turns the device back: act 0 (off) after an on, 1 (on) after an off.
ON = True
ACT = 0
SERVICE = "turn_on_for"
Adapter = TpLinkTurnOnFor

CASES = [
    pytest.param((True, 0, "turn_on_for", TpLinkTurnOnFor), id="turn_on_for"),
    pytest.param((False, 1, "turn_off_for", TpLinkTurnOffFor), id="turn_off_for"),
]


@pytest.fixture(autouse=True, params=CASES)
def action_case(request, monkeypatch):
    for name, value in zip(("ON", "ACT", "SERVICE", "Adapter"), request.param, strict=True):
        monkeypatch.setattr(sys.modules[__name__], name, value)


def iot_requests(delay: int, context: dict | None = None) -> list:
    """The IOT plug's requests, in order: the switch, the clear, the add, then the read in one request."""
    context = context or {}
    return [
        query_call({**context, "system": {"set_relay_state": {"state": int(ON)}}}),
        query_call({**context, "count_down": {"delete_all_rules": {}}}),
        query_call(
            {**context, "count_down": {"add_rule": {"enable": 1, "delay": delay, "act": ACT, "name": "deviceside"}}}
        ),
        query_call({**context, "count_down": {"get_rules": {}}, "system": {"get_sysinfo": {}}}),
    ]


def smart_requests(delay: int) -> list:
    return [
        query_call({"set_device_info": {"device_on": ON}}),
        query_call({"remove_countdown_rules": {"remove_all": True}}),
        query_call({"add_countdown_rule": {"enable": True, "delay": delay, "desired_states": {"on": not ON}}}),
        # Never null params for the rules: a P110 answers -1008.
        query_call({"get_device_info": None, "get_countdown_rules": {"start_index": 0}}),
    ]


async def test_iot_plug_sends_the_four_requests_in_order(hass, setup_production):
    rig = iot_rig(hass, on=not ON)

    response = await call(hass, SERVICE, {"entity_id": "switch.plug", "duration": 90})

    assert response == {"switch.plug": CONFIRMED}
    assert rig.query.await_args_list == iot_requests(90)
    assert rig.refresh.await_count == 1


async def test_iot_wall_switch_takes_the_plugs_calls(hass, setup_production):
    rig = iot_rig(hass, device_type=DeviceType.WallSwitch)

    response = await call(hass, SERVICE, {"entity_id": "switch.plug", "duration": 90})

    assert response == {"switch.plug": CONFIRMED}
    assert rig.query.await_args_list == iot_requests(90)


async def test_iot_outlet_names_its_child_id_in_every_request(hass, setup_production):
    allow_labs(hass)
    child_id = f"{IOT_ID}01"
    rig = iot_outlet_rig(hass, child_id=child_id)

    response = await call(hass, SERVICE, {"entity_id": "switch.outlet", "duration": 90})

    assert response == {"switch.outlet": CONFIRMED}
    assert rig.query.await_args_list == iot_requests(90, {"context": {"child_ids": [child_id]}})
    # The other outlet is left alone.
    assert rig.wire.on[f"{IOT_ID}00"] is False
    assert rig.wire.rules[f"{IOT_ID}00"] == []


async def test_smart_plug_sends_the_four_requests_in_order(hass, setup_production):
    allow_labs(hass)
    rig = smart_rig(hass)

    response = await call(hass, SERVICE, {"entity_id": "switch.plug", "duration": 90})

    assert response == {"switch.plug": CONFIRMED}
    assert rig.query.await_args_list == smart_requests(90)
    assert rig.refresh.await_count == 1


@pytest.mark.parametrize(
    ("entity_id", "device_type", "parent_type"),
    [
        ("switch.plug", DeviceType.Plug, DeviceType.Strip),
        ("switch.plug", DeviceType.Plug, DeviceType.Hub),
        ("light.bulb", DeviceType.Bulb, None),
        ("light.bulb", DeviceType.Dimmer, DeviceType.WallSwitch),
    ],
)
async def test_smart_children_and_lights_send_to_their_own_protocol(
    hass, setup_production, entity_id, device_type, parent_type
):
    allow_labs(hass)
    rig = smart_rig(hass, entity_id, device_type, parent_type)

    response = await call(hass, SERVICE, {"entity_id": entity_id, "duration": 90})

    assert response == {entity_id: CONFIRMED}
    assert rig.query.await_args_list == smart_requests(90)


async def test_a_running_rule_is_cleared_before_the_add(hass, setup_production):
    # A spent rule blocks the add with -10 (probe 4): the clear always runs.
    spent = {"id": "OLD", "name": "t", "enable": 0, "delay": 0, "act": 0, "remain": 0}
    rig = iot_rig(hass, rules=[spent])

    response = await call(hass, SERVICE, {"entity_id": "switch.plug", "duration": 5})

    assert response == {"switch.plug": CONFIRMED}
    assert rig.wire.rules[None][0]["id"] == "RULE01"


async def test_confirmed_needs_the_state_and_the_running_rule(hass, setup_production):
    rig = iot_rig(hass)
    await call(hass, SERVICE, {"entity_id": "switch.plug", "duration": 5})
    assert rig.wire.on[None] is ON
    assert rig.wire.rules[None] == [
        {"id": "RULE01", "name": "deviceside", "enable": 1, "delay": 5, "act": ACT, "remain": 5}
    ]


# Each is a read-back that leaves the rule unconfirmed; the rules are built in the test, from the case's ACT.
HELD = {
    "no_rule": lambda act: [],
    "spent": lambda act: [{"enable": 0, "delay": 0, "act": act, "remain": 0}],
    "other_delay": lambda act: [{"enable": 1, "delay": 4, "act": act, "remain": 4}],
    "other_way": lambda act: [{"enable": 1, "delay": 5, "act": 1 - act, "remain": 5}],
}


@pytest.mark.parametrize("held_name", list(HELD))
async def test_iot_without_the_running_rule_reports_sent(hass, setup_production, held_name):
    held = {"rule_list": HELD[held_name](ACT)}
    rig = iot_rig(hass)
    wire = rig.wire

    def reply(request: dict) -> dict:
        found = wire(request)
        if "get_rules" in request.get("count_down", {}):
            found["count_down"]["get_rules"] = {"err_code": 0, **held}
        return found

    rig.query.side_effect = reply

    response = await call(hass, SERVICE, {"entity_id": "switch.plug", "duration": 5})

    assert response == {"switch.plug": {**SENT, "detail": "timer_not_reported"}}


async def test_iot_state_other_than_asked_reports_sent(hass, setup_production):
    rig = iot_rig(hass)
    wire = rig.wire

    def reply(request: dict) -> dict:
        found = wire(request)
        if "get_sysinfo" in request.get("system", {}):
            found["system"]["get_sysinfo"]["relay_state"] = int(not ON)
        return found

    rig.query.side_effect = reply

    response = await call(hass, SERVICE, {"entity_id": "switch.plug", "duration": 5})

    assert response == {"switch.plug": {**SENT, "detail": "timer_not_reported"}}


async def test_smart_without_the_running_rule_reports_sent(hass, setup_production):
    allow_labs(hass)
    rig = smart_rig(hass)
    wire = rig.wire

    def reply(request: dict) -> dict:
        found = wire(request)
        if "get_countdown_rules" in request:
            found["get_countdown_rules"]["rule_list"][0]["desired_states"] = {"on": ON}
        return found

    rig.query.side_effect = reply

    response = await call(hass, SERVICE, {"entity_id": "switch.plug", "duration": 5})

    assert response == {"switch.plug": {**SENT, "detail": "timer_not_reported"}}


async def test_a_failed_read_back_reports_sent(hass, setup_production):
    rig = iot_rig(hass)
    wire = rig.wire

    def reply(request: dict) -> dict:
        if "get_rules" in request.get("count_down", {}):
            raise ConnectionError("gone")
        return wire(request)

    rig.query.side_effect = reply

    response = await call(hass, SERVICE, {"entity_id": "switch.plug", "duration": 5})

    assert response == {"switch.plug": {**SENT, "detail": "readback_failed"}}
    assert rig.refresh.await_count == 1


@pytest.mark.parametrize("fail", ["set_relay_state", "delete_all_rules", "add_rule"])
async def test_an_iot_error_code_rejects_the_target_and_still_refreshes(hass, setup_production, fail):
    rig = iot_rig(hass)
    wire = rig.wire

    def reply(request: dict) -> dict:
        found = wire(request)
        for commands in found.values():
            if fail in commands:
                commands[fail] = {"err_code": -1, "err_msg": "module not support"}
        return found

    rig.query.side_effect = reply

    with pytest.raises(HomeAssistantError) as raised:
        await call(hass, SERVICE, {"entity_id": "switch.plug", "duration": 5})

    assert raised.value.translation_key == "targets_failed"
    assert raised.value.translation_placeholders == {"summary": "switch.plug: error"}
    assert rig.refresh.await_count == 1


async def test_a_smart_device_error_on_the_add_rejects_the_target(hass, setup_production):
    # A SMART device without the countdown component answers the add with an error (plan decision 7).
    allow_labs(hass)
    rig = smart_rig(hass, rules=[{"id": "C0", "enable": True, "delay": 60, "desired_states": {"on": False}}])
    rig.wire.rules[0]["enable"] = True
    wire = rig.wire

    def reply(request: dict) -> dict:
        if "remove_countdown_rules" in request:
            return {"remove_countdown_rules": None}  # the clear did nothing: the armed rule blocks the add
        return wire(request)

    rig.query.side_effect = reply

    with pytest.raises(HomeAssistantError) as raised:
        await call(hass, SERVICE, {"entity_id": "switch.plug", "duration": 5})

    assert raised.value.translation_placeholders == {"summary": "switch.plug: error"}


async def test_a_failed_add_warns_the_device_may_be_switched_with_no_timer(hass, setup_production, caplog):
    rig = iot_rig(hass)
    wire = rig.wire

    def reply(request: dict) -> dict:
        found = wire(request)
        if "add_rule" in found.get("count_down", {}):
            found["count_down"]["add_rule"] = {"err_code": -1, "err_msg": "module not support"}
        return found

    rig.query.side_effect = reply

    with pytest.raises(HomeAssistantError):
        await call(hass, SERVICE, {"entity_id": "switch.plug", "duration": 5})

    assert "so the device may be switched with no timer running" in caplog.text
    assert "so HA may show the old values" not in caplog.text


async def test_a_smart_read_answered_with_an_error_code_is_a_failed_read_back(hass, setup_production):
    # A multi-request returns the device's error as the method's result (python-kasa), here -1008 PARAMS.
    allow_labs(hass)
    rig = smart_rig(hass)
    wire = rig.wire

    def reply(request: dict) -> dict:
        found = wire(request)
        if "get_countdown_rules" in request:
            found["get_countdown_rules"] = -1008
        return found

    rig.query.side_effect = reply

    response = await call(hass, SERVICE, {"entity_id": "switch.plug", "duration": 5})

    assert response == {"switch.plug": {**SENT, "detail": "readback_failed"}}


async def test_labs_off_the_iot_plug_runs(hass, setup_production):
    iot_rig(hass, "switch.plug")

    assert await call(hass, SERVICE, {"entity_id": "switch.plug", "duration": 5}) == {"switch.plug": CONFIRMED}


@pytest.mark.parametrize("entity_id", ["switch.outlet", "switch.smart", "light.bulb"])
async def test_labs_off_an_outlet_a_smart_plug_and_a_smart_light_refuse(hass, setup_production, entity_id):
    rigs = {
        "switch.outlet": lambda: iot_outlet_rig(hass),
        "switch.smart": lambda: smart_rig(hass, "switch.smart"),
        "light.bulb": lambda: smart_rig(hass, "light.bulb", DeviceType.Bulb),
    }
    rig = rigs[entity_id]()

    assert await refusal(hass, SERVICE, {"entity_id": entity_id, "duration": 5}) == "labs_off"
    assert not rig.query.await_args_list


async def test_an_iot_light_is_not_built_with_labs_on_or_off(hass, setup_production):
    rig = iot_rig(hass, "light.bulb", DeviceType.Bulb)
    for labs in (False, True):
        allow_labs(hass, labs)
        assert await refusal(hass, SERVICE, {"entity_id": "light.bulb", "duration": 5}) == "not_built"
    assert not rig.query.await_args_list


async def test_a_device_not_loaded_is_class_unknown(hass, setup_production):
    entry, _ = tplink_entry(hass, iot_device(DeviceType.Plug, None), loaded=False)
    add_tplink_entity(hass, entry, "switch.plug", "unused")

    assert await refusal(hass, SERVICE, {"entity_id": "switch.plug", "duration": 5}) == "class_unknown"


async def test_a_smart_light_refuses_light_fields(hass, setup_production):
    # Only turn_on_for takes light fields; turn_off_for's request has none.
    if not ON:
        pytest.skip("turn_off_for has no light fields")
    allow_labs(hass)
    rig = smart_rig(hass, "light.bulb", DeviceType.Bulb)

    assert (
        await refusal(hass, SERVICE, {"entity_id": "light.bulb", "duration": 5, "brightness": 50})
        == "fields_not_tested"
    )
    assert not rig.query.await_args_list


@pytest.mark.parametrize(
    ("asked", "sent", "detail"),
    [
        ({"days": 2}, 86400, {"clamped_to": 86400}),  # the device's own cap
        (30.4, 30, {"clamped_to": 30}),  # whole seconds
        (0.2, 1, {"clamped_to": 1}),  # never 0: the device stores a 0 s rule disabled
    ],
)
async def test_duration_is_fitted_to_whole_seconds_from_1_to_24_hours(hass, setup_production, asked, sent, detail):
    rig = iot_rig(hass)

    response = await call(hass, SERVICE, {"entity_id": "switch.plug", "duration": asked})

    assert response == {"switch.plug": {**CONFIRMED, **detail}}
    assert rig.query.await_args_list[2].args[0]["count_down"]["add_rule"]["delay"] == sent


def test_the_levels_are_the_plans():
    scope = Adapter.scope
    assert scope.level("switch", ("iot_plug",)) is Level.VERIFIED
    for name in ("iot_strip_outlet", "smart_plug", "smart_strip_child", "smart_hub_child"):
        assert scope.level("switch", (name,)) is Level.LABS
    assert scope.level("light", ("smart_light",)) is Level.LABS
    assert IOT_LIGHT in scope.not_built
    assert scope.capabilities == TIMER_CAPABILITIES
    assert (scope.duration.min_s, scope.duration.max_s, scope.duration.step_s) == (1, 86400, 1)
