# Control4

What DeviceSide's features do on Control4, their limits, and what DeviceSide changes in your setup. What applies
to every integration is in [integrations.md](../../integrations.md); which devices each feature is proven on is
on the [device compatibility page](../../device-compatibility.md); how the calls work, and what was measured, is
in [internals.md](internals.md).

Lights on the core `control4` integration, dimmers and light groups alike. A group driver's group gets one command for
all its lights. One from the open-source [Light Group driver](https://github.com/skialpine/control4-group-lighting)
or Finite Labs' "Zigbee 3 Light Group" driver takes its lights' classes; any other's runs only with Labs on. Changes
made in Composer show once the Control4 integration reloads. DeviceSide uses that
integration's own connection to the controller, so it needs no sign-in of its own. A light it can't tie to a Control4
item is refused (`not_addressable`).

## Device classes

Every Control4 light gets the same commands, and its driver decides what they do, so classes follow the driver.

### Zigbee 3 Light driver

A light on Finite Labs' "Zigbee 3 Light" driver. A raise or lower ramps smoothly from where the light is, and `stop`
halts it where it is, whichever way it runs. Tried on Hue White Ambiance 5/6" Retrofit Downlights
([`LTD010`](../../device-compatibility.md#hue-white-ambiance-56-retrofit-downlight), Philips 5996411U5) joined to
Control4's Zigbee with no Hue bridge, alone and grouped, by one contributor
([measurements](internals.md#tested-behavior)). Other bulbs on this driver get the same commands, untried.

### Control4 lights

Every other driver that says it can stop a ramp. It gets the Zigbee 3 Light driver's commands, untried: the ramp is the
one Home Assistant sends every Control4 dimmer ([why](internals.md#what-decides-the-call)). A driver that says nothing
runs only with Labs on. If you try one, please report whether `stop` halts the ramp where it is: Integrations >
[DeviceSide](https://my.home-assistant.io/redirect/integration/?domain=deviceside) > Configure > Report a device test
result or bug. One report per driver.

### Lights whose driver can't stop a ramp

A light whose Control4 driver says it can't stop a ramp ignores a stop, so a raise or lower couldn't be halted when
you let go. Raise, lower and `stop` are refused (`no_known_method`); reading and setting color temperature still
work. Two drivers were seen to say so ([measurements](internals.md#tested-behavior)): Chowmain's "Link Client - Light",
which also jumps straight to the new level, and Control4's own Philips Hue driver.

## Smooth dimming

The light runs the ramp itself, and `stop` reads back where it halted.

- A ramp takes at most about 65 s, so a longer `sweep_time` is clamped.
- Changing direction, or the limit, mid-ramp with no `stop` between costs that move up to a quarter of a second: the
  light is halted first, then moved from where it stopped.
- Calling the same raise or lower again while its ramp runs, as a remote that repeats while held does, sends nothing
  (`already_fading`). The ramp keeps its speed.

## Flash-free turn-on

`set_attributes` sets `color_temp_kelvin` and nothing else. Home Assistant shows a Control4 light as brightness-only,
so this is the only way to set its color temperature, and the field is missing from the action's form: send it in
YAML.

- The kelvin is clamped to the light's own range, and the result carries `clamped_to`.
- A light with no color temperature is left `unchanged` (`fields_dropped`), so the rest of a room still changes.
- A light that is off stays off and comes on at the new value. It reports `sent` (`stored_while_off`), not
  `confirmed`.
- The color temperature lasts until Control4 next applies the light's On Color preset.
- `brightness`, `min_brightness` and `max_brightness` are refused (`fields_not_tested`): Home Assistant's own turn-on
  always sends a level, so one stored while off would be lost. Colors are dropped: no full-color Control4 light has
  been tested.

## Get attributes

`get_attributes` reads `brightness` and `color_temp_kelvin` from Control4 itself. Home Assistant shows no color
temperature for these lights.

- Brightness is up to a second old mid-ramp. Home Assistant's own state can be several seconds old.
- Control4 keeps color temperature in tens of kelvin, so a light set to 2203 reads 2200.
- A light that is off reports no brightness.
