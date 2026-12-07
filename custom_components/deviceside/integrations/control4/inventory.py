"""What the Director says about its lights that a call can't wait to read: which are light groups and their members,
and which lights' drivers say they can't stop a ramp (classes.py). Read as each Control4 entry loads and held here,
so expand_group and capability() need no I/O. A change made in Composer shows after the Control4 entry next reloads.
docs/integrations/control4/internals.md, `inventory`.

- Groups: a light whose driver lists lights in a multi-select device selector property is a native group: one light
  item that takes one command and sends it to its lights itself. A tested group driver's groups expand to their
  members; any other's have unknown membership, which core runs in Labs, as one command.
- Stops: what each light item's own capabilities say of `supports_brightness_stop`, where they say it.
- Drivers: each light item's driver file, from the same item list.
"""

import json
import logging
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant, callback

from .director import CAPABILITIES, item_id
from ...core.errors import describe
from ...core.models import Target
from ...core.resolver import resolve_members
from ...core.runtime import get_runtime

_LOGGER = logging.getLogger(__name__)

# The group drivers whose groups were tested: the open-source Light Group driver and Finite Labs' Zigbee 3 Light Group.
TESTED_GROUP_DRIVERS = frozenset({"light_group.c4z", "zigbee3_light_group.c4z"})
ZIGBEE3_LIGHT_DRIVER = "zigbee3_light.c4z"
# Classed single-light drivers (classes.DRIVER_CLASSES), never read as group drivers: a selector added by an update
# would otherwise take their lights out of their class.
LIGHT_DRIVERS = frozenset({ZIGBEE3_LIGHT_DRIVER})
# How core's control4 light platform picks its lights (light.py: CONTROL4_CATEGORY, CONTROL4_ENTITY_TYPE).
_LIGHTS_CATEGORY = "lights"
_LIGHT_ITEM_TYPE = 7
# Every item's capabilities in one request.
_CAPABILITIES_URI = f"/api/v1/items/variables?varnames={quote(CAPABILITIES)}"
_KEY = "control4_inventory"


@dataclass(slots=True)
class Inventory:
    """One Control4 entry's: each group's light item id to its members' item ids (None for an untested group driver's),
    whether each item says it can stop a ramp, where it says, and each light item's driver file."""

    groups: dict[int, tuple[int, ...] | None] = field(default_factory=dict)
    stops: dict[int, bool] = field(default_factory=dict)
    drivers: dict[int, str] = field(default_factory=dict)


def _held(hass: HomeAssistant) -> dict[str, Inventory]:
    return get_runtime(hass).integration_state.setdefault(_KEY, {})


def held(hass: HomeAssistant, target: Target) -> Inventory | None:
    """The target's entry's inventory, or None before it has loaded."""
    return _held(hass).get(target.config_entry.entry_id)


def _inventory(hass: HomeAssistant, target: Target) -> Inventory:
    return held(hass, target) or Inventory()


def is_group(hass: HomeAssistant, target: Target) -> bool:
    return item_id(target) in _inventory(hass, target).groups


def expand_group(hass: HomeAssistant, target: Target) -> list[Target] | None:
    """The group's lights that have a Control4 light entity, sorted by entity_id."""
    if (members := _inventory(hass, target).groups.get(item_id(target))) is None:
        return None
    return resolve_members(hass, get_runtime(hass).registry, target, "control4", (str(member) for member in members))


def light_drivers(items: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    """Each light item's driver item, the light's parent in core's item list (runtime_data.director_all_items)."""
    by_id = {item["id"]: item for item in items if "id" in item}
    return {
        item["id"]: by_id[item["parentId"]]
        for item in by_id.values()
        if item.get("type") == _LIGHT_ITEM_TYPE
        and _LIGHTS_CATEGORY in item.get("categories", ())
        and item.get("parentId") in by_id
    }


def members_property(properties: list[dict[str, Any]]) -> str | None:
    """The name of the driver's multi-select device selector, the property a group driver lists its lights in."""
    return next(
        (row["name"] for row in properties if row.get("type") == "DEVICE_SELECTOR" and row.get("multiselect")), None
    )


def parse_members(properties: list[dict[str, Any]], name: str) -> tuple[int, ...]:
    """The light item ids in the driver's property `name`; none for a group with no lights chosen."""
    value = next((row.get("value") for row in properties if row.get("name") == name), None)
    return tuple(int(part) for part in str(value or "").split(",") if part.strip().isdecimal())


def parse_stops(rows: list[dict[str, Any]]) -> dict[int, bool]:
    """Each item's `supports_brightness_stop`, for the items whose capabilities give it as true or false."""
    stops = {}
    for row in rows:
        dynamic = row.get("value", {}).get("DynamicCapabilities") if isinstance(row.get("value"), dict) else None
        if (
            isinstance(dynamic, dict)
            and isinstance(stop := dynamic.get("supports_brightness_stop"), bool)
            and "id" in row
        ):
            stops[row["id"]] = stop
    return stops


async def _properties(director: Any, driver: int) -> list[dict[str, Any]]:
    return json.loads(await director.send_get_request(f"/api/v1/items/{driver}/properties"))


async def _load_groups(director: Any, drivers: dict[int, dict[str, Any]], inventory: Inventory) -> None:
    """A tested group driver's groups are each read for members; one read per other driver file says whether it is
    a group driver."""
    by_file: dict[str, list[tuple[int, int]]] = {}
    for light, driver in sorted(drivers.items()):
        by_file.setdefault(driver.get("filename", ""), []).append((driver["id"], light))
    for file, lights in by_file.items():
        if file in LIGHT_DRIVERS:
            continue
        if file in TESTED_GROUP_DRIVERS:
            for driver, light in lights:
                inventory.groups[light] = await _members(director, driver)
            continue
        try:
            group = members_property(await _properties(director, lights[0][0])) is not None
        except Exception as err:  # noqa: BLE001 - only that driver's lights are left plain lights
            _LOGGER.warning(
                "A Control4 light driver's properties couldn't be read (%s); its lights run as plain lights",
                describe(err),
            )
            continue
        if group:
            inventory.groups.update(dict.fromkeys((light for _, light in lights), None))


async def _members(director: Any, driver: int) -> tuple[int, ...] | None:
    """A tested group's members; None, so it runs whole in Labs, when they can't be read."""
    try:
        properties = await _properties(director, driver)
        if (name := members_property(properties)) is None:
            raise ValueError("no members property")
        return parse_members(properties, name)
    except Exception as err:  # noqa: BLE001 - one group's failure leaves only that group in Labs
        _LOGGER.warning(
            "A Control4 light group's members couldn't be read (%s); it runs whole, only with Labs on", describe(err)
        )
        return None


async def load(hass: HomeAssistant, control4: ConfigEntry) -> None:
    """Read the entry's groups and stop flags and hold them, replacing what was held for it. A tested group whose read
    fails runs whole, in Labs; a failed capabilities read leaves the stop flags empty."""
    runtime = getattr(control4, "runtime_data", None)
    director = getattr(runtime, "director", None)
    drivers = light_drivers(getattr(runtime, "director_all_items", None) or [])
    inventory = Inventory(drivers={light: driver.get("filename", "") for light, driver in drivers.items()})
    await _load_groups(director, drivers, inventory)
    try:
        inventory.stops = parse_stops(json.loads(await director.send_get_request(_CAPABILITIES_URI)))
    except Exception as err:  # noqa: BLE001 - a light that says nothing is unclassed, so in Labs (classes.py)
        _LOGGER.warning(
            "Control4 lights' capabilities couldn't be read (%s); lights not classed by their driver run only with "
            "Labs on",
            describe(err),
        )
    _held(hass)[control4.entry_id] = inventory
    _LOGGER.debug(
        "control4: %d light groups with %s members; %d lights can't stop, %d say nothing of it",
        len(inventory.groups),
        [None if members is None else len(members) for members in inventory.groups.values()],
        sum(not stop for stop in inventory.stops.values()),
        len(drivers.keys() - inventory.stops.keys()),
    )


async def setup(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Load each Control4 entry's inventory now if it is loaded, and again each time it loads."""
    for control4 in hass.config_entries.async_entries("control4"):

        @callback
        def changed(control4: ConfigEntry = control4) -> None:
            if control4.state is ConfigEntryState.LOADED:
                entry.async_create_background_task(hass, load(hass, control4), "control4 inventory")

        entry.async_on_unload(control4.async_on_state_change(changed))
        if control4.state is ConfigEntryState.LOADED:
            await load(hass, control4)
