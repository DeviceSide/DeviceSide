"""Control4's device classes (docs/evidence.md, Device classes): what the light's driver does with the call.

DeviceSide sends every Control4 light the same Director commands, and the driver behind the light item decides what
they do. The class keys on what the driver says it can do, read with the inventory as the Control4 entry loads, then
on the driver:

- `no_stop`: a light whose capabilities say `supports_brightness_stop: false`. It ignores a stop, and its Director shows
  a ramp's end at once (Tested behavior on Chowmain's Link Client and Control4's own Hue driver), so a stop can't be
  sent or confirmed, and a raise or lower couldn't be halted. Link Client also jumps to the level, ignoring the time.
- `zigbee3_light`: a light on Finite Labs' "Zigbee 3 Light" driver (`zigbee3_light.c4z`), the driver the passes ran on.
- `other`, the default class: every other light that says it can stop, Documented on the pass-through request route
  (docs/integrations/control4/internals.md, What decides the call). A light that says nothing either way is unclassed
  (None), so it runs only with Labs on.

A light group is classed by its members (inventory.expand_group). Before its entry's inventory has loaded, a light is
unclassed too, as whether its driver can stop isn't known yet.
"""

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from . import inventory
from .director import item_id
from ...const import DOCS_URL
from ...core.models import Target
from ...core.scope import OTHER, NoKnownMethod, documented, verified

NO_STOP = "no_stop"
ZIGBEE3_LIGHT = "zigbee3_light"
CLASSES = {name: frozenset({Platform.LIGHT}) for name in (NO_STOP, ZIGBEE3_LIGHT, OTHER)}
# A light's class by its driver's file, where that alone decides it.
DRIVER_CLASSES = {inventory.ZIGBEE3_LIGHT_DRIVER: ZIGBEE3_LIGHT}

_SOURCE = DOCS_URL + "docs/integrations/control4/index.md#lights-whose-driver-cant-stop-a-ramp"
_WHAT = "lights whose driver can't stop a ramp"
# raise_brightness, lower_brightness (fade.py) and stop: a move nothing can halt would run to its end.
MOVE_NO_KNOWN_METHOD = {
    NO_STOP: NoKnownMethod(
        what=_WHAT,
        reason="The light's driver says it can't stop a ramp, so a raise or lower couldn't be halted",
        source=_SOURCE,
    )
}
STOP_NO_KNOWN_METHOD = {
    NO_STOP: NoKnownMethod(
        what=_WHAT, reason="The light's driver says it can't stop a ramp, and it ignores the stop", source=_SOURCE
    )
}
MOVE_LEVELS = {**verified(ZIGBEE3_LIGHT), **documented(OTHER)}
# get_attributes and set_attributes read and write every driver alike.
LEVELS = {**verified(ZIGBEE3_LIGHT), **documented(NO_STOP, OTHER)}


def capability(hass: HomeAssistant, target: Target) -> str | None:
    """Control4's IntegrationInfo.capability: the light's class by what its driver says, then by its driver."""
    if (held := inventory.held(hass, target)) is None:
        return None
    item = item_id(target)
    stops = held.stops.get(item)
    if stops is False:
        return NO_STOP
    if (cls := DRIVER_CLASSES.get(held.drivers.get(item, ""))) is not None:
        return cls
    return OTHER if stops else None
