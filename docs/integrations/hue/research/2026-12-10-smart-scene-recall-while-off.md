# Smart scene recall while every light is off (2026-12-10)

Probe date: 2026-12-10, for issue #688. Home Assistant 2026.11.3 (its Hue integration pins `aiohue==4.9.0`), Hue Bridge
`BSB002`, software `1978753000`, API `1.78.0`. One room of three Signify lights: the color light (`LCA016`,
firmware `1.164.2`), the white light (`LWA012`, `1.163.1`) and the ambiance light (`LTA009`, `1.163.1`).

The call under test is what Home Assistant's `HueSmartSceneEntity` sends: `PUT /clip/v2/resource/smart_scene/<id>`
with `{"recall": {"action": "activate"}}`. Method: a throwaway smart scene on that room, made through CLIP v2 with two
clock-time slots, each targeting a throwaway scene: slot A (from midnight, so current) and slot B (starting 11 minutes
after P1). The event stream logged every light, grouped_light, scene and smart_scene event; the smart scene and each
light were read before and after every step. Times are from the request's send.

## Creating the smart scene activates it

| Sent | Stream | Time |
|---|---|---|
| `POST /clip/v2/resource/smart_scene` | `add` with `state: active` and `transition_duration: 60000` (not sent); slot A's scene recalled; all three lights `on: true` with slot A's values | 0.8 s |

So the room was already on with slot A's look when P0 began.

## P0: room off

| Sent | Stream | Time |
|---|---|---|
| `grouped_light` `on: true` (already on) | the room's grouped_light only; no light change | 0.3 s |
| `grouped_light` `on: false` | each light `on: false`; then slot A's scene `inactive` and the smart scene `state: inactive` | lights 0.1 s, smart scene 1.1 s |

While inactive, the smart scene still holds `active_timeslot` (slot A's id and today's weekday).

## P1: activate with every light off

| Sent | Stream | Time |
|---|---|---|
| `smart_scene` `recall: activate` (200, reply in 0.28 s) | smart scene `state: active` | 0.15 s |
| | slot A's scene `static`; all three lights `on: true`; room `on: true` | 1.18 s |
| | nothing more but a 1-mirek change on the ambiance light | to 30 s |

Every light turned on and stayed on, with slot A's values. The lights already held those values from the creation
recall, so the stream shows only `on`, not whether a recall writes values to an off light. P2 and P3 weren't run: they
need P1 to leave the lights off.

## P4: room off while active and on

| Sent | Stream | Time |
|---|---|---|
| `light.turn_off` on the room's Home Assistant light | each light `on: false`; slot A's scene `inactive`; smart scene `state: inactive` | lights within 0.25 s, smart scene 1.0 to 1.25 s |

Turning the room off deactivates the smart scene, and it stays inactive (checked again at 15 s).

## What it supports

Keep the refusal. The bridge's activation turns the room's lights on, so set_scene can't send it to preset an off
room. A "run set_scene on turn-off" automation would turn the lights back on.

One run, on one room.
