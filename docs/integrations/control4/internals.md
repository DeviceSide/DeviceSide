# Control4 internals

How the Control4 adapters address a target, what they send and read back, and what was measured on real hardware.
What a user sees is in [index.md](index.md) and isn't repeated here; what every integration shares is in
[internals.md](../../internals.md). Result and detail codes are in the code. Code comments cite the sections here.

## Addressing

Through the core integration's pyControl4 `C4Director` (`runtime_data.director`), borrowed for each call, so
DeviceSide holds no connection or credentials of its own. The unique ID is the Director item ID. Commands go to
`/api/v1/items/<id>/commands` (`send_post_request`), reads to `/api/v1/items/<id>/variables?varnames=…`
(`send_get_request`). A light group is one item: it takes one command (`inventory`).

## What decides the call

Every light item is the Director's light proxy, which takes the same requests whatever the driver behind it, and the
driver maps each to its device. So a class keys on what the driver declares, then on the driver
([code read and probe](research/2026-11-29-driver-capabilities.md)):

- **`RAMP_TO_LEVEL`**, which `raise_brightness` and `lower_brightness` send: core's own turn-on and turn-off send it to
  every dimmer, through pyControl4's `ramp_to_level`, with the same `LEVEL` and `TIME`. The Zigbee 3 Light driver's
  passes are on it ([records](test-records/_manual.json)). The one departure seen, Link Client ignoring `TIME`, is on
  a driver that says it can't stop, so `no_stop` holds it.
- **`SET_BRIGHTNESS_STOP`**, which `stop` sends and a move needs to halt a ramp first: no other software sends it, so it
  goes only where the light's `Navigator Dynamic Capabilities` say `supports_brightness_stop: true`. A light that says
  false ignores it (`no_stop`, Tested behavior); one that says nothing is unclassed. Every light item read on a project
  says one or the other. A driver that ignored a stop it claims would read halted at once and report `confirmed`, so the
  flag is the guard: each driver seen ignoring a stop says false, and each saying true that was tried halted.
- **`SET_COLOR_TARGET`** in color temperature mode, which `set_attributes` sends: nobody else sends it either, and it
  goes only to a light whose capabilities give `supports_color_correlated_temperature` and a range (`set_attributes`).
- **Reads** send nothing.

## Modules

One section per adapter module, named after it.

### `director`

- **Token.** An expired Director token (`BadToken`) fails the call with `error` until core's own poll refreshes it, as
  for core's own commands.
- **Level.** `Brightness Percent` (0 to 100). The tested lights report no `LIGHT_LEVEL`; it is read only so a light
  that reports it alone shows in the log. Lit means a level above 0. `Brightness Target Percent` is where a ramp is
  heading, equal to the level at rest. Values arrive as numbers, or as text for a light that has never reported. A
  level outside 0 to 100 rejects the target.
- **Ordering.** One lock per item, held by a move from its read to its ramp (a halt of a ramp already running
  included) and by a stop for its halt. Core takes it before the concurrency slot (`gather`'s `hold`), so a call
  waiting on a busy light holds no slot, and nothing under it takes a slot. With it, a stop that arrives during a move
  is sent after the ramp that move starts. A stop sent right behind a ramp halted the tested group where it was
  (Tested behavior); a light that ignored one would report `still_fading`.

### `inventory`

Read as each Control4 entry loads and held, since `expand_group` and `capability` have no I/O. A light item's
driver is its parent item, in core's item list (`runtime_data.director_all_items`).

- **Groups.** One properties read (`GET /api/v1/items/<driver>/properties`) per unclassed light driver file: a driver
  with a multi-select `DEVICE_SELECTOR` property is a group driver, listing its members' item ids. A tested one's groups
  (`light_group.c4z`, `zigbee3_light_group.c4z`) are each read; any other's membership is left unknown. A member is the
  HA light entity with that unique ID; one with none is left out. A tested group whose read fails is left unknown too,
  logged. Control4's Hue driver can stand for a Hue bridge group, whose members are on the bridge, so it is a plain
  light.
- **Stops.** Every item's `Navigator Dynamic Capabilities` in one request
  (`GET /api/v1/items/variables?varnames=…`): each item's `supports_brightness_stop`, where it gives one. A failed read
  leaves every light unclassed but by its driver, logged.

### `classes`

The class keys on what the light's driver says it can do, then on the driver (`classes.py`):

- `no_stop`: capabilities say `supports_brightness_stop: false`. No known method for `stop`, `raise_brightness` or
  `lower_brightness`: the driver ignores `SET_BRIGHTNESS_STOP` and its Director shows a ramp's end at once (Tested
  behavior), so a stop can't be sent or confirmed, and a move couldn't be halted (every move needs a stop at least as
  strong). Chowmain's Link Client also jumps to `RAMP_TO_LEVEL`'s level, ignoring its time.
- `zigbee3_light`: the driver is `zigbee3_light.c4z`. The Director doesn't name the bulb. The driver updates itself
  by default.
- `other`, the default: every other light that says `supports_brightness_stop: true` (What decides the call). One
  that says nothing is unclassed (None).

A light group is classed by its members, so one with a `no_stop` member falls back to its members on a move or a
stop: the rest run, and that one is refused. Before its entry's inventory has loaded, a light is unclassed (None).

### `fade`

`raise_brightness` and `lower_brightness`. A read first: the Director holds the level, refreshed about once a second
mid-ramp and exact once a ramp has halted, so no transition cache is kept and no call resolver is needed. A read that
shows a ramp (level and target apart) is not moved from: its level may be a second old, and a ramp just begun still
reads the level it left (0 for a ramp from off, 11 ms in), which a lower would pass by as off. The adapter sends
`SET_BRIGHTNESS_STOP` and reads again after 0.1 s and, if the ramp still shows, after 0.15 s more
(`MOVE_SETTLE_DELAYS_S`, the first two waits of `stop`'s schedule; counted from the stop's reply, as these waits are,
the second read would have shown 19 of the 20 timed halts). Those waits are inside the light's lock and the move's
concurrency slot, which is why they are cut short; if the Director still shows a ramp after them, the move starts from
that read. One ramp is left running: the adapter's own to the end this call asks for. Nothing is sent then, so a
repeated call can't re-time the ramp from a stale level: `unchanged` (`already_fading`). Whose ramp it is comes from
the last command the adapter sent the light (`director.own_ramp_end`: the level of its last `RAMP_TO_LEVEL`, cleared
by its `stop` and forgotten once that ramp's time has passed, so a ramp to the same level after that time, from a
scene or from core's own turn-on, is not taken for it; one that replaces the adapter's ramp inside that time still is,
and runs on at its own speed), held in memory and never used as the light's level. The record is per item: a stop sent
to a group doesn't clear a member bulb's. A lower to the very limit a raise is ramping to counts as the same ramp.
What the Director shows can't say: it goes on showing a ramp for a moment after a `stop` has halted it, so a press
right behind a stop finds a ramp that is no longer the adapter's own, sends a second `SET_BRIGHTNESS_STOP` (which
changes nothing on a halted light) and waits for the halt to show. A ramp halted from Control4 inside that same moment
is the one case still read as running. For up to about 70 ms after a ramp is sent the Director still shows the light
at rest (Ramp start, below), so an opposite move that arrives in that window, as two calls an automation fires
together, is not halted and moves from the level shown. The halt-then-ramp sequence ran on hardware (DeviceSide's own
actions, below). Then one `RAMP_TO_LEVEL {LEVEL, TIME}`, sent as a whole percent and whole milliseconds (the adapter's
rounding; core sends fractions) for the distance left at the `sweep_time`'s speed, at most 65535 ms for a full range
(`RAMP_LIMITS`). `LEVEL` 0 ends off, as core's own turn-off sends it (`ramp_to_level(0, ...)`); a limit above 0 is
sent as at least 1. From off the level reads 0, so the whole range is the distance. An on/off light lacks brightness,
so the dispatcher leaves it unchanged (`fields_dropped`).

### `stop`

`SET_BRIGHTNESS_STOP`, with no parameters, to every target first. Then up to four reads per target, after waits of
0.1, 0.15, 0.3 and 0.6 s, ending at the first that shows level and target equal (`SETTLE_DELAYS_S`,
sized from the stop timings below); the waits hold no concurrency slot. `confirmed` when lit with level and target
equal, `sent` (`still_fading`) when they still differ (Control4 hadn't shown the halt yet, the driver ignored the
stop, or a new move began meanwhile), `sent` (`halt_not_reported`) on
a driver with no target, `unchanged` (`off`) at rest at 0. An on/off light is refused (`not_dimmable`) with nothing
sent, as is one whose driver can't stop (`no_known_method`, `classes`).

### `get_attributes`

Core's entity shows the level as of its last poll of the Director (`DEFAULT_SCAN_INTERVAL`, 5 s, a user option), and
no color temperature; this reads the Director itself. One read of `Brightness Percent`, `LIGHT_LEVEL` (see Level),
`LIGHT_STATE`, `Current CCT` and `Current Color Mode`, logged with its values as every read of the Director's
variables is (`director.read_variables`). Brightness is reported when above 0; `color_temp_kelvin` when the mode is 1
(color temperature, the only mode measured) and the light reports one. An off light with neither returns an empty row,
as does a light that reports `LIGHT_STATE` and no level. A read with neither a level nor `LIGHT_STATE` rejects the
target.

### `set_attributes`

`color_temp_kelvin` only, declared `unlisted` in the adapter's scope so the dispatcher doesn't drop it for an entity
that lists brightness alone. The `services.yaml` filter hides the field from the action's form for such an entity, so
it is sent from YAML. A read of `Navigator Dynamic Capabilities` first. A light with no such variable, or whose
`supports_color_correlated_temperature` isn't true, lacks the field: `unchanged` with `fields_dropped`, nothing sent.
Capabilities that can't be read, or that claim a color temperature without a real
`color_correlated_temperature_min`/`max` range, reject the target. The kelvin is clamped to the range and a clamped
result carries `clamped_to`. Then `SET_COLOR_TARGET {LIGHT_COLOR_TARGET_COLOR_CORRELATED_TEMPERATURE,
LIGHT_COLOR_TARGET_MODE: 1}`, as pyControl4's `set_color_temperature` sends it, to every target first. Then a
read-back per target, on `stop`'s schedule, ending at the first read that shows the light off or heading for the
kelvin: `Target CCT` equal to it with `Target Color Mode` 1, or `Current CCT` equal to it with `Current Color Mode` 1.
The target shows a new value within 0.2 s and the current one most of a second later (color temperature timing,
below), so the target is what confirms. `confirmed` when lit and heading for it, `sent` (`color_temp_not_reported`)
when lit and not, `sent` (`stored_while_off`) when off, `sent` (`readback_failed`) when a read-back fails or holds no
level. Heading for it means the Director's target shows it, in the tens of kelvin the Director holds: it reports a
color temperature rounded down to 10 K, so the kelvin sent matches a report up to 9 K below it; whether the target
also shows it for a lit bulb that can't obey, as one with no power, is unmeasured, so `confirmed` here is the
Director's word, not yet proven to be the bulb's.

## Tested behavior

Measured by one contributor on a CORE 5 controller (OS 4.3.0), Hue White Ambiance 5/6" downlights (`LTD010`, firmware
1.163.5) on the "Zigbee 3 Light" driver, alone and as a "Light Group" driver group, Home Assistant 2026.11 and
pyControl4 2.0.2, 2026-11-10 to 2026-11-17 unless dated. Each entry's runs and timings:
[measurements](research/2026-11-10-measurements.md).

- **A ramp.** Mid-ramp the level variable updates about once a second; at rest the Director holds a whole percent,
  equal to the target, even after core's fractional turn-on. `brightness_rate_max` is 65535 ms on a bulb, 86400000 on
  the group.
- **A stop.** `SET_BRIGHTNESS_STOP` halts a ramp either way, with level and target equal, and changes nothing at rest.
  The halt showed on a read sent 39 to 162 ms after the stop's POST in 15 of 16 timed stops on the group, and on the
  first read on a bulb in 3 of 4; once the light halted about half a second late. Sent straight behind a ramp, it
  halted the light where it was.
- **A ramp's start.** For up to about 70 ms after a `RAMP_TO_LEVEL` the Director still shows the light at rest; from
  off the level reads 0 at 11 ms in.
- **DeviceSide's own actions** ran halt-then-ramp, the own-ramp rule with its time limit, and `stop`, each as
  `fade` and `stop` describe.
- **Reads.** A variable an item lacks returns no row and no error; the lights report no `LIGHT_LEVEL`. A light added
  but never paired reports `"0"` as text. Capabilities arrive as `{"DynamicCapabilities": {…}}`.
- **Color temperature.** On a lit light `Target CCT` shows the new value within 0.2 s and `Current CCT` 0.76 to 0.91 s
  after the POST. The Director holds tens of kelvin, rounded down. Set while off, both show it for about 1.2 s, then
  the old value; the next turn-on brings the light up at the new one. It holds through a ramp until Control4 applies
  the light's On Color preset. Adding `LIGHT_COLOR_TARGET_X`/`Y` changes nothing. Only mode 1 (color temperature) was
  measured: the lights say `supports_color: false`.
- **The stored on-level** (`SET_PRESET_LEVEL`) holds for Control4's `ON` only: core's `light.turn_on` sends its own
  level.
- **Lights that can't stop, 2026-11-17.** On Control4's Philips Hue driver and Chowmain's "Link Client - Light", the
  Director shows a ramp's end at once and a stop changes nothing; the Hue driver's strips ramped on and didn't halt,
  and a Link Client dimmer jumped to the level. Both say `supports_brightness_stop: false`.
- **Group members, 2026-11-17 and 2026-11-28.** The Light Group driver lists its lights in `Lights`, and the Zigbee 3
  Light Group driver in `Member Lights`, each a multi-select device selector of light item ids; the group's light item
  names none. On the Zigbee 3 Light Group a stop 3 s into an 8 s ramp from 100 to 10 left it and its three lights at
  66 within 250 ms ([probe](research/2026-11-28-zigbee3-light-group.md)).
