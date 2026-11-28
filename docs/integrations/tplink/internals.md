# TP-Link internals

What a user sees is in [index.md](index.md) and isn't repeated here; what every integration shares is in
[internals.md](../../internals.md). Code comments cite the sections here. Sources: the
[call patterns research](../../research/2026-11-28-tplink-call-patterns.md) (python-kasa and core pinned there) and
the [KP115 probe](../../research/2026-11-28-tplink-kp115-probe.md), cited below as research and probe sections.

## Addressing

A device's class is read from the core tplink config entry's python-kasa device object,
`entry.runtime_data.parent_coordinator.device` and its `children`, by name: neither `kasa` nor
`homeassistant.components.tplink` is imported. The entity is the device's primary entity, whose unique_id is core's
`legacy_device_id(device)` (`tplink/entity.py`, `_get_feature_unique_id`), or for a light the mac, unless it has a
parent or children or is an IOT dimmer (`tplink/light.py`, `_get_backwards_compatible_light_unique_id`). Sources:
[research](../../research/2026-11-28-tplink-call-patterns.md#6-transport-and-classes).

## The countdown

Neither python-kasa nor core writes a countdown (research §1, §2), so every call goes through python-kasa's public
`device.protocol.query(...)` with the raw request. A SMART child's protocol wraps it in `control_child` with the child's
`device_id`
([smartprotocol.py#L498-L529](https://github.com/python-kasa/python-kasa/blob/0580eacc3e9433c69cbf733427ddb14140b46b41/kasa/protocols/smartprotocol.py#L498-L529));
an IOT outlet's request adds `{"context": {"child_ids": [id]}}`, as python-kasa's own `_query_helper` does
([iotdevice.py#L232-L243](https://github.com/python-kasa/python-kasa/blob/0580eacc3e9433c69cbf733427ddb14140b46b41/kasa/iot/iotdevice.py#L232-L243)).

| | IOT (namespace `count_down`) | SMART |
|---|---|---|
| switch | `system.set_relay_state {state}` | `set_device_info {device_on}` |
| clear | `count_down.delete_all_rules {}` | `remove_countdown_rules {remove_all: true}` |
| add | `count_down.add_rule {enable: 1, delay, act, name: "deviceside"}` | `add_countdown_rule {enable: true, delay, desired_states: {on}}` |
| read | `count_down.get_rules {}` and `system.get_sysinfo {}`, one request | `get_device_info` and `get_countdown_rules {start_index: 0}`, one request |
| running | a rule with `enable: 1`; `remain` s; `act` 0 off, 1 on | a rule with `enable: true`; `remain` s; `desired_states.on` |

IOT's calls are the KP115's (probe §2 to §5); they match tplink-smarthome-api's (research §7). SMART's are the `tapo`
library's, the only implementation found (research §7); python-kasa's fixtures show the rule it reads (research §2).

- **Switch, clear, add, in that order.** On IOT an off cancels a running rule and an on to a plug already on leaves it
  (probe §3), so the switch goes first and can't cancel the new rule. A spent rule stays in the list, disabled, and
  blocks the next add with `-10 "table is full"` (probe §4), so the clear always runs; `tapo` clears before every add
  for the same reason on a P110. A failed clear or add leaves the switch made: nothing switches it back.
- **Range: 1 s to 86400 s, whole seconds.** The KP115 accepts 86400 s and answers 86401 s, 604800 s and -1 s with
  `-3 "invalid argument"`; 0 s returns an id but stores the rule disabled, and it never fires, so 0 is never sent
  (probe §5). SMART's 24 h is `tapo`'s cap, the Tapo app's maximum.
- **Judge.** `confirmed` when the read shows the state asked for and a running rule with the delay sent that switches
  the other way; else `sent`, `timer_not_reported`. A device error raises, so the target comes back rejected.
- **One call per target at a time.** A per-target lock keeps one call's switch, clear and add together, so another's
  clear can't land between them. An outlet's requests also queue on its strip's protocol lock (research §6).
- **Home Assistant's state** is refreshed on the entry's parent coordinator after every call, whatever came of it;
  core polls every 5 s otherwise.

### Reading the rules

- **IOT.** A rule reads `{id, name, enable, delay, act, remain}`, `remain` in whole seconds (probe §1). An outlet's
  state is its entry in `sys_info.children`. `sys_info.next_action.schd_sec` is the fire time in seconds since local
  midnight, with no date, so `remain` is the time-left source (probe, `sys_info` while a rule runs).
- **SMART: `{"start_index": 0}`, never empty params.** A P110 answers `params: null` with `-1008`, and `tapo` sends `{}`
  (research §7). python-kasa drops empty params, `{}` included, from a lone request to a device and from each method of
  a multi-request, a child's too
  ([#L132-L133](https://github.com/python-kasa/python-kasa/blob/0580eacc3e9433c69cbf733427ddb14140b46b41/kasa/protocols/smartprotocol.py#L132-L133),
  [#L218-L222](https://github.com/python-kasa/python-kasa/blob/0580eacc3e9433c69cbf733427ddb14140b46b41/kasa/protocols/smartprotocol.py#L218-L222),
  [#L482-L485](https://github.com/python-kasa/python-kasa/blob/0580eacc3e9433c69cbf733427ddb14140b46b41/kasa/protocols/smartprotocol.py#L482-L485)),
  so `{}` would go out as no params. `{"start_index": 0}` is what python-kasa's own fixture dumper sends
  ([smartrequests.py#L74-L77](https://github.com/python-kasa/python-kasa/blob/0580eacc3e9433c69cbf733427ddb14140b46b41/devtools/helpers/smartrequests.py#L74-L77),
  [#L227-L231](https://github.com/python-kasa/python-kasa/blob/0580eacc3e9433c69cbf733427ddb14140b46b41/devtools/helpers/smartrequests.py#L227-L231)),
  and it survives.
- **SMART errors in a multi-request.** python-kasa raises a device error only for a lone request; in a multi-request it
  returns the `SmartErrorCode` as that method's result
  ([#L216](https://github.com/python-kasa/python-kasa/blob/0580eacc3e9433c69cbf733427ddb14140b46b41/kasa/protocols/smartprotocol.py#L216),
  [#L300-L302](https://github.com/python-kasa/python-kasa/blob/0580eacc3e9433c69cbf733427ddb14140b46b41/kasa/protocols/smartprotocol.py#L300-L302),
  [#L434-L436](https://github.com/python-kasa/python-kasa/blob/0580eacc3e9433c69cbf733427ddb14140b46b41/kasa/protocols/smartprotocol.py#L434-L436)),
  as a child's multi-request always does
  ([#L517-L524](https://github.com/python-kasa/python-kasa/blob/0580eacc3e9433c69cbf733427ddb14140b46b41/kasa/protocols/smartprotocol.py#L517-L524)).
  A result that isn't a dict is raised as the device's error.

### One rule per device

`get_attributes` reads the first running rule, as a device holds one: the SMART fixtures report
`countdown_rule_max_count: 1` (research §2, P110(UK) 1.3.0), and the KP115 answers a second `add_rule` with `-10`
(probe §2). A spent rule (`enable` 0 or false) isn't running, so it gives no `timer`. The row is
[`core/timer.py`](../../../custom_components/deviceside/core/timer.py)'s.

### A manual switch during a countdown

- **IOT, on the KP115:** a button off, or `set_relay_state` off as core sends it, cancels a running off rule (`enable:
  0`, `remain: 0`), and a later on doesn't restore it; an on to the plug already on leaves the rule running (probe §3).
  An on rule (`turn_off_for`) under a manual switch wasn't probed.
- **SMART: unsourced.** No primary source says whether a plain on or off cancels, restarts or leaves a rule (research
  §2).

## Kasa lights

Not built: no source names the countdown namespace of an IOT bulb, dimmer or light strip. python-kasa registers its
IOT `Countdown` module on bulbs, at `countdown` (see [Upstream defects](#upstream-defects)), not on dimmers, and its
fixture dumper asks for no countdown, so no fixture holds a reply (research §2). Other implementations send
`count_down` to plugs alone (research §7). A probe of `count_down get_rules` and `countdown get_rules` on an IOT bulb
or dimmer, as probe §1 ran them, settles it.

## Smooth moves and stop

No call in python-kasa starts, stops or steps a level change, and no fixture names one, on any class, so a move
couldn't stop where the user lets go; Hubitat's drivers emulate one with a hub-side loop (research §4).

## Upstream defects

### python-kasa's IOT countdown namespace

python-kasa's IOT `Countdown` module queries the namespace `countdown`
([iotstrip.py#L121, #L352](https://github.com/python-kasa/python-kasa/blob/0580eacc3e9433c69cbf733427ddb14140b46b41/kasa/iot/iotstrip.py#L121);
[iotbulb.py#L238](https://github.com/python-kasa/python-kasa/blob/0580eacc3e9433c69cbf733427ddb14140b46b41/kasa/iot/iotbulb.py#L238)).
A KP115(UK) on firmware 1.0.20 answers it `{"err_code": -1, "err_msg": "module not support"}` and serves the countdown
at `count_down` (probe §1), the name its `active_mode` reports and other implementations use (research §2, §7).
python-kasa drops a module whose namespace answers that error
([iotmodule.py#L69-L76](https://github.com/python-kasa/python-kasa/blob/0580eacc3e9433c69cbf733427ddb14140b46b41/kasa/iot/iotmodule.py#L69-L76)),
so if strips and bulbs name it as this plug does, the module never loads on any device it's registered on. Strips and
bulbs weren't probed.

Upstream issue: [python-kasa#1871](https://github.com/python-kasa/python-kasa/issues/1871).
