"""Control4's inventory, read as the Control4 entry loads: Light Group driver groups are native, and each light's
driver names its class (classes.py)."""

import json
from unittest.mock import call as director_call

import pytest
from homeassistant.config_entries import ConfigEntryState

from custom_components.deviceside.core.resolver import resolve
from custom_components.deviceside.core.runtime import get_runtime
from custom_components.deviceside.integrations.control4 import INTEGRATION, inventory

from .conftest import CONFIRMED, SENT
from ...conftest import allow_labs, call, refusal
from ...fixtures.control4 import FakeDirector, add_control4_light, control4_entry, failing

DRIVER_ITEM, GROUP = 199, 200
# An untested group driver's driver item and its group's light item.
OTHER_DRIVER, OTHER_GROUP = 94, 204
# A light item as core's control4 light platform picks one.
LIGHT = {"type": 7, "categories": ["lights"]}
ITEMS = [
    {"id": DRIVER_ITEM, "parentId": 14, "filename": "light_group.c4z"},
    {"id": GROUP, "parentId": DRIVER_ITEM, **LIGHT},
    {"id": 90, "parentId": 14, "filename": "zigbee_light.c4z"},
    {"id": 101, "parentId": 90, **LIGHT},
    {"id": 92, "parentId": 14, "filename": "zigbee3_light.c4z"},
    {"id": 103, "parentId": 92, **LIGHT},
    {"id": OTHER_DRIVER, "parentId": 14, "filename": "other_group.c4z"},
    {"id": OTHER_GROUP, "parentId": OTHER_DRIVER, **LIGHT},
    {"id": 300, "parentId": 14, "type": 7},
]
CAPABILITIES = director_call("/api/v1/items/variables?varnames=Navigator%20Dynamic%20Capabilities")
# One properties read per unclassed driver file, in the order of each file's first light item, then the capabilities.
LOAD = [*(director_call(f"/api/v1/items/{driver}/properties") for driver in (90, DRIVER_ITEM, OTHER_DRIVER))]
LOAD.append(CAPABILITIES)


def selector(name: str, value: str, multiselect: bool = True) -> dict:
    return {"name": name, "type": "DEVICE_SELECTOR", "multiselect": multiselect, "value": value}


def capabilities(item: int, stops: bool | None) -> dict:
    dynamic = {"dimmer": True} if stops is None else {"dimmer": True, "supports_brightness_stop": stops}
    return {"id": item, "varName": "Navigator Dynamic Capabilities", "value": {"DynamicCapabilities": dynamic}}


def group_director(members: str | None = "101,102,103", no_stop: tuple[int, ...] = ()) -> FakeDirector:
    """A Director whose Light Group driver lists `members` (None: it has no members property) and whose `no_stop`
    lights say they can't stop; every light item reads as the fake's one light."""
    director = FakeDirector()
    variables = director.send_get_request.side_effect

    async def get(uri: str) -> str:
        if uri.endswith("/properties"):
            rows = {
                DRIVER_ITEM: [
                    *([] if members is None else [selector("Lights", members)]),
                    selector("Tracked Light", "", multiselect=False),
                ],
                198: [selector("Lights", "")],
                OTHER_DRIVER: [selector("Members", "101")],
                92: [selector("Linked Lights", "101")],
            }.get(int(uri.split("/")[-2]), [])
            return json.dumps([{"name": "Log Level", "value": "3 - Info"}, *rows])
        if uri == CAPABILITIES.args[0]:
            rows = [capabilities(item, item not in no_stop) for item in (GROUP, 101, 102, *no_stop)]
            return json.dumps([*rows, capabilities(90, None), {"id": 91, "value": "x"}])
        return await variables(uri)

    director.send_get_request.side_effect = get
    return director


async def office(hass, director: FakeDirector):
    """The group and two of its three lights as core's control4 integration registers them; the third has no
    entity. The group's members are loaded."""
    entry = control4_entry(hass, director)
    entry.runtime_data.director_all_items = ITEMS
    add_control4_light(hass, entry, "light.office", unique_id=str(GROUP))
    add_control4_light(hass, entry, "light.left", unique_id="101")
    add_control4_light(hass, entry, "light.right", unique_id="102")
    await inventory.load(hass, entry)
    return entry


def target(hass, entity_id: str):
    return resolve(hass, get_runtime(hass).registry, entity_id)


def test_a_group_driver_lists_its_lights_in_a_multi_select_device_selector():
    assert inventory.members_property([selector("Tracked Light", "", False), selector("Member Lights", "1")]) == (
        "Member Lights"
    )
    assert inventory.members_property([{"name": "Log Level", "value": "3 - Info"}]) is None


def test_a_light_s_stop_flag_is_read_where_it_says_one():
    rows = [
        capabilities(1, False),
        capabilities(2, True),
        capabilities(3, None),
        {"id": 4, "value": "x"},
        {"value": {}},
    ]
    assert inventory.parse_stops(rows) == {1: False, 2: True}


def test_a_light_item_s_driver_is_its_parent():
    """Only light items core makes entities of: type 7, in the lights category."""
    drivers = inventory.light_drivers([*ITEMS, {"parentId": 1}])
    assert {light: driver["filename"] for light, driver in drivers.items()} == {
        GROUP: "light_group.c4z",
        101: "zigbee_light.c4z",
        103: "zigbee3_light.c4z",
        OTHER_GROUP: "other_group.c4z",
    }


def test_members_are_the_lights_property_s_item_ids():
    assert inventory.parse_members([{"name": "Lights", "value": "2415, 2411,x"}], "Lights") == (2415, 2411)
    assert inventory.parse_members([{"name": "Lights", "value": "2415"}], "Member Lights") == ()
    assert inventory.parse_members([{"name": "Lights", "value": ""}], "Lights") == ()
    assert inventory.parse_members([], "Lights") == ()


async def test_a_group_expands_to_its_lights_with_entities(hass):
    director = group_director()
    await office(hass, director)

    group = target(hass, "light.office")
    assert group.is_group
    assert [member.entity_id for member in INTEGRATION.expand_group(hass, group)] == ["light.left", "light.right"]
    assert not target(hass, "light.left").is_group
    assert director.send_get_request.await_args_list == LOAD


MEMBERS = {"capabilities": ["other"], "member_capabilities": {"light.left": "other", "light.right": "other"}}


@pytest.mark.parametrize(
    ("action", "data", "row", "commands"),
    [
        ("get_attributes", {}, {"brightness": 40.0, "color_temp_kelvin": 3200}, []),
        ("raise_brightness", {}, SENT, ["RAMP_TO_LEVEL"]),
        ("lower_brightness", {}, SENT, ["RAMP_TO_LEVEL"]),
        ("set_attributes", {"color_temp_kelvin": 2700}, CONFIRMED, ["SET_COLOR_TARGET"]),
        ("stop", {}, CONFIRMED, ["SET_BRIGHTNESS_STOP"]),
    ],
)
async def test_a_group_gets_one_command(hass, action, data, row, commands):
    director = group_director()
    await office(hass, director)
    director.log.clear()

    assert await call(hass, action, {"entity_id": "light.office", **data}) == {"light.office": {**row, **MEMBERS}}
    assert {item for _, item in director.log} == {GROUP}
    assert [command for command, _ in director.log if command != "get"] == commands


@pytest.mark.parametrize(
    ("action", "row", "command"),
    [("raise_brightness", SENT, "RAMP_TO_LEVEL"), ("stop", CONFIRMED, "SET_BRIGHTNESS_STOP")],
)
async def test_a_group_with_a_light_that_can_t_stop_moves_its_other_lights_alone(hass, action, row, command):
    director = group_director(no_stop=(101,))
    await office(hass, director)
    director.log.clear()

    assert await call(hass, action, {"entity_id": "light.office"}) == {"light.right": {**row, "capability": "other"}}
    assert {item for _, item in director.log} == {102}
    assert [name for name, _ in director.log if name != "get"] == [command]


async def test_when_reads_fail_a_tested_group_runs_whole_in_labs_and_other_drivers_lights_are_plain(hass, caplog):
    director = group_director()
    failing(director, "send_get_request")
    entry = await office(hass, director)

    assert inventory._held(hass)[entry.entry_id].groups == {GROUP: None}
    assert INTEGRATION.expand_group(hass, target(hass, "light.office")) is None
    assert "it runs whole, only with Labs on" in caplog.text
    assert "its lights run as plain lights" in caplog.text
    assert "lights not classed by their driver run only with Labs on" in caplog.text
    assert str(DRIVER_ITEM) not in caplog.text
    assert INTEGRATION.capability(hass, target(hass, "light.left")) is None


async def test_a_tested_group_with_no_members_property_runs_whole_in_labs(hass, caplog):
    entry = await office(hass, group_director(members=None))

    assert inventory._held(hass)[entry.entry_id].groups[GROUP] is None
    assert "no members property" in caplog.text


async def test_setup_loads_a_loaded_entry_and_again_when_it_loads(hass, setup_production):
    director = group_director("101")
    entry = await office(hass, director)
    get_runtime(hass).integration_state.clear()
    deviceside = hass.config_entries.async_entries("deviceside")[0]

    await inventory.setup(hass, deviceside)
    assert target(hass, "light.office").is_group

    director.send_get_request.reset_mock()
    entry.mock_state(hass, ConfigEntryState.LOADED)
    await hass.async_block_till_done()
    assert director.send_get_request.await_args_list == LOAD


async def test_a_light_whose_driver_can_t_stop_is_refused_every_move_with_nothing_sent(hass):
    """Its driver ignores a stop (Tested behavior), so a raise or lower couldn't be halted."""
    director = group_director(no_stop=(101,))
    await office(hass, director)
    director.log.clear()

    for action in ("raise_brightness", "lower_brightness", "stop"):
        assert await refusal(hass, action, {"entity_id": "light.left"}) == "no_known_method"
    assert director.log == []
    assert await call(hass, "stop", {"entity_id": "light.right"}) == {
        "light.right": {**CONFIRMED, "capability": "other"}
    }


async def test_with_labs_off_a_light_runs_on_its_driver_or_on_saying_it_can_stop(hass):
    """A Zigbee 3 light runs by its driver, saying nothing of stopping; another runs where it says it can stop."""
    entry = await office(hass, group_director())
    add_control4_light(hass, entry, "light.desk", unique_id="103")
    add_control4_light(hass, entry, "light.porch", unique_id="999")
    allow_labs(hass, False)

    assert not target(hass, "light.desk").is_group
    assert await call(hass, "stop", {"entity_id": "light.desk"}) == {
        "light.desk": {**CONFIRMED, "capability": "zigbee3_light"}
    }
    assert await call(hass, "stop", {"entity_id": "light.left"}) == {"light.left": {**CONFIRMED, "capability": "other"}}
    assert await refusal(hass, "stop", {"entity_id": "light.porch"}) == "labs_off"


async def test_a_zigbee_3_light_that_says_it_can_t_stop_is_no_stop(hass):
    entry = await office(hass, group_director(no_stop=(103,)))
    add_control4_light(hass, entry, "light.desk", unique_id="103")

    assert INTEGRATION.capability(hass, target(hass, "light.desk")) == "no_stop"


async def test_an_untested_group_driver_s_group_runs_whole_in_labs_alone(hass):
    entry = await office(hass, group_director())
    add_control4_light(hass, entry, "light.other", unique_id=str(OTHER_GROUP))
    director = entry.runtime_data.director
    director.log.clear()

    group = target(hass, "light.other")
    assert group.is_group
    assert INTEGRATION.expand_group(hass, group) is None
    assert await call(hass, "stop", {"entity_id": "light.other"}) == {"light.other": CONFIRMED}
    assert {item for _, item in director.log} == {OTHER_GROUP}
    allow_labs(hass, False)
    assert await refusal(hass, "stop", {"entity_id": "light.other"}) == "labs_off"


async def test_each_group_of_a_tested_driver_is_read(hass, caplog):
    director = group_director()
    entry = control4_entry(hass, director)
    entry.runtime_data.director_all_items = [
        {"id": DRIVER_ITEM, "filename": "light_group.c4z"},
        {"id": GROUP, "parentId": DRIVER_ITEM, **LIGHT},
        {"id": 198, "filename": "light_group.c4z"},
        {"id": 201, "parentId": 198, **LIGHT},
    ]
    await inventory.load(hass, entry)
    held = inventory._held(hass)[entry.entry_id]
    assert held.groups == {GROUP: (101, 102, 103), 201: ()}

    failing(director, "send_get_request", after=1)
    await inventory.load(hass, entry)
    assert inventory._held(hass)[entry.entry_id].groups == {GROUP: (101, 102, 103), 201: None}
    assert "it runs whole, only with Labs on" in caplog.text
