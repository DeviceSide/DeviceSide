"""One target's calls stay together: two actions on one device never interleave their switch, clear and add."""

import asyncio

from .conftest import call
from ...fixtures.tplink import iot_rig


async def test_two_calls_to_one_device_run_one_after_the_other(hass, setup_production):
    rig = iot_rig(hass)
    wire = rig.wire

    async def slow(request: dict) -> dict:
        await asyncio.sleep(0)  # a real device answers later: every request yields
        return wire(request)

    rig.query.side_effect = slow

    await asyncio.gather(
        call(hass, "turn_on_for", {"entity_id": "switch.plug", "duration": 5}),
        call(hass, "turn_off_for", {"entity_id": "switch.plug", "duration": 7}),
    )

    # The clear and the add of one call are never split by the other's: a second add would answer -10.
    delays = [
        request["count_down"]["add_rule"]["delay"]
        for (request,), _ in rig.query.await_args_list
        if "add_rule" in request.get("count_down", {})
    ]
    sequence = [next(iter(next(iter(r.values())))) for (r,), _ in rig.query.await_args_list]
    assert delays == [5, 7]
    assert sequence == ["set_relay_state", "delete_all_rules", "add_rule", "get_rules"] * 2
