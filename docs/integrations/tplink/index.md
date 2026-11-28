# TP-Link

What DeviceSide's features do on TP-Link's Kasa and Tapo devices, their limits, and what DeviceSide changes in your
setup. What applies to every integration is in [integrations.md](../../integrations.md); which devices each feature is
proven on is on the [device compatibility page](../../device-compatibility.md); how the calls work, and what was
measured, is in [internals.md](internals.md).

Kasa and Tapo plugs, wall switches, power strip outlets and hub switches, and Tapo bulbs, dimmers and light strips, on
the core `tplink` integration. DeviceSide runs each device's own countdown, which Home Assistant doesn't offer:
`turn_on_for`, `turn_off_for`, and the running countdown in `get_attributes`. Every call stays on your network.

**No smooth dimming, color changes or `stop`**: see
[what can't be done](../../integrations.md#what-cant-be-done-and-why).

**Auto-off is Home Assistant's.** On a Tapo device that has it, Home Assistant's TP-Link integration shows an auto-off
switch, its delay in minutes and when it next turns off
([research](../../research/2026-11-28-tplink-call-patterns.md#3-auto-off-set_auto_off-clear_auto_off)): use those. Kasa
devices have no auto-off call, and no TP-Link device has auto-on, so DeviceSide offers neither here.

## Device classes

DeviceSide tells TP-Link devices apart by python-kasa's device type, and by whether the device speaks the older Kasa
protocol (IOT) or Tapo's (SMART), as Home Assistant's own TP-Link integration reads it
([internals](internals.md#addressing)). Some newer Kasa models speak Tapo's, so they're in the Tapo classes. A device's
main switch or light takes the countdown; a strip's all-outlets switch and TP-Link's other entities are refused
(`not_addressable`).

### Kasa plugs and switches

Kasa plugs and wall switches (KP115, HS100, HS103, KP105, HS200, HS210, KS200 and the like). A KP115 was probed: its
countdown runs on the device, reads back the time left, and is cancelled by a turn off
([probe](../../research/2026-11-28-tplink-kp115-probe.md#results)). Wall switches take the plug's calls (python-kasa
makes them plugs), unprobed.

### Kasa strip outlets

The outlets of a Kasa power strip (HS300, KP303, KP400). Each has its own countdown, sent as the plug's with the
outlet's id, as other implementations send it ([research](../../research/2026-11-28-tplink-call-patterns.md#7-signal)).
No strip has been probed.

### Tapo plugs and switches

Tapo plugs and wall switches that aren't on a strip or hub, and Kasa models that speak Tapo's protocol (KP125M, KS205,
EP25 and the like). The countdown call comes from the `tapo` library, and python-kasa's device dumps show the rule it
sets ([research](../../research/2026-11-28-tplink-call-patterns.md#smart-tapo-newer-kasa)). Nobody has run it on a
device yet.

### Tapo strip outlets

The outlets of a Tapo power strip (P300, P304M). Each has its own countdown, sent through the strip as python-kasa
sends an outlet any call ([research](../../research/2026-11-28-tplink-call-patterns.md#smart-tapo-newer-kasa)).

### Tapo hub switches

Tapo smart switches paired to a Tapo hub (S210, S220). Their dumps list the countdown, and the call goes through the
hub ([research](../../research/2026-11-28-tplink-call-patterns.md#6-transport-and-classes)).

### Tapo lights

Tapo bulbs, dimmers and light strips, and a dimmer that is part of another Tapo device (KS240). Their dumps list the
countdown ([research](../../research/2026-11-28-tplink-call-patterns.md#smart-tapo-newer-kasa)). `turn_on_for` takes no
light fields here: the light comes on as it was last, and a call with brightness or a color is refused
(`fields_not_tested`): sending them takes another call, which no source shows on these lights
([research](../../research/2026-11-28-tplink-call-patterns.md#5-set-while-off-set_attributes)).

### Kasa lights

Kasa bulbs, dimmers and light strips. Timed actions aren't built (`not_built`): python-kasa's own countdown module
asks for it under a name a Kasa plug doesn't answer to, and no source or probe says which name a Kasa bulb or dimmer
answers to ([internals](internals.md#kasa-lights)).

## Turn on with timer

The device runs the countdown itself, from 1 s to 24 h in whole seconds. DeviceSide switches the device, replaces its
countdown with the new one, then reads it back: `confirmed` when it runs as asked. Home Assistant's state is
refreshed straight after.

- **One countdown per device or outlet.** A new one replaces any countdown already on it.
- **A failed call may still have switched the device.** The switch goes first and isn't undone, so an error after it
  leaves the device switched with no countdown running. The error says so.

## Turn off with timer

The device runs the countdown and confirms it, as for turn on.

**Cancelling either timer.** On a Kasa plug, a turn off from Home Assistant or the plug's button cancels a
`turn_on_for` countdown, and a later turn on doesn't bring it back; a turn on while it is already on leaves the
countdown running ([probe](../../research/2026-11-28-tplink-kp115-probe.md#results)). What a turn on does to a
`turn_off_for` countdown is untested.

**On Tapo, a manual switch may leave the countdown running**: no source says what it does. If you try it, please
report what happens: Integrations > [DeviceSide](https://my.home-assistant.io/redirect/integration/?domain=deviceside)
> Configure > Report a device test result or bug.

## Get attributes

`get_attributes` reads the device's countdown: a running one is the `timer`, with the time left as the device
reports it. With none running, the row has no `timer`. It reports nothing else on TP-Link.
