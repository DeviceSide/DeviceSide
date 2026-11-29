# The Zigbee 3 Light Group driver, 2026-11-28

Research note. One probe of Finite Labs' "Zigbee 3 Light Group" driver (`zigbee3_light_group.c4z`) on a CORE 5
controller (OS 4.3.0), its group of three Hue White Ambiance 5/6" downlights (`LTD010`, firmware 1.163.5) on the
"Zigbee 3 Light" driver, sent and timed in-process by a probe in Home Assistant through the Director.

- **Members.** The driver item's properties list the group's lights in `Member Lights`, a multi-select device selector
  of light item ids; the group's light item names none.
- **A stop.** `RAMP_TO_LEVEL` from 100 to 10 over 8 s, then `SET_BRIGHTNESS_STOP` 3 s in: the group read 77 mid-ramp,
  then level and target 66 within 250 ms of the stop; each of the three lights read 66.
- **Color temperature.** `SET_COLOR_TARGET` for 4000 K in mode 1: the group's `Target CCT` showed it at about 250 ms
  and `Current CCT` at about 800 ms; each light read 4000.
- The group was then set back to 100 % and 2700 K.
