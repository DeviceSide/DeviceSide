# What decides a call on Control4: core's requests and what each driver declares

Research note, 2026-11-29. A code read of Home Assistant core's `control4` light platform and pyControl4, and one read
of a Control4 project's light items. It is the basis for the class of lights on drivers no pass names
([internals](../internals.md#what-decides-the-call)).

**Question.** DeviceSide sends every Control4 light the same Director requests, and the light's driver maps each to
its device. Which of those requests does other software already send to every driver, and where none does, does the
driver say whether it takes it?

## Core's requests

Home Assistant core 2026.10.4 and pyControl4 2.0.2, the versions in `pyproject.toml`'s lock.

- **Every dimmer gets `RAMP_TO_LEVEL`.** Core's light entity sends `ramp_to_level` for a turn-on or turn-off of any
  light in the dimmer coordinator, with or without a transition
  ([`light.py`](https://github.com/home-assistant/core/blob/2026.10.4/homeassistant/components/control4/light.py#L220-L262)),
  and pyControl4's `ramp_to_level` posts `RAMP_TO_LEVEL {LEVEL, TIME}` to the item's commands
  ([`light.py`](https://github.com/lawtancool/pyControl4/blob/v2.0.2/pyControl4/light.py#L40-L53)). A light outside
  that coordinator gets `SET_LEVEL`, and no brightness in Home Assistant.
- **Nothing sends `SET_BRIGHTNESS_STOP`.** Core has no stop, and pyControl4 has no call for it.
- **Nothing sends `SET_COLOR_TARGET`.** pyControl4 has `set_color_temperature`, but core never calls it: its lights are
  brightness-only.

## What each driver declares

Every light item's `Navigator Dynamic Capabilities` on one project (CORE 5, OS 4.3.0), read through the Director in one
request: the light items core makes entities of (type 7, category `lights`), grouped by their driver's file. Each
declares `supports_brightness_stop`; none leaves it out.

| Driver file | Lights | `supports_brightness_stop` | `supports_color_correlated_temperature` |
|---|---|---|---|
| `zigbee3_light.c4z` | 13 | true | true |
| `zigbee3_light_group.c4z` | 1 | true | true |
| `light_group.c4z` | 3 | true | true |
| `esphome_light.c4z` | 2 | true | false (not a dimmer) |
| `HA.Light.c4z` | 24 | true on 14, false on 10 (those not dimmers) | true on 3 |
| `chowmain_link_light.c4z` | 26 | false | false |
| `control4_philips_hue_light.c4z` | 1 | false | true |
| `group_dimmer.c4i` | 1 | false | false |

The two drivers seen to ignore a stop, Chowmain's Link Client and Control4's Philips Hue driver
([measurements](2026-11-10-measurements.md)), both declare false.
