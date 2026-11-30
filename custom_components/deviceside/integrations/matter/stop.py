"""Matter stop: Level Stop and StopMoveStep to each light, then one read of its RemainingTime, which says whether
anything still moves (docs/integrations/matter/internals.md, stop)."""

import asyncio
import logging
from dataclasses import dataclass
from typing import ClassVar

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .addressing import (
    NO_OVERRIDE,
    color_remaining_time_path,
    has_color,
    level_remaining_time_path,
    light_reason,
    make_command,
    matter_client,
    node_for,
    node_id_from_unique_id,
    onoff_attr_path,
    onoff_endpoint,
)
from .classes import LIGHT_ACTIONS
from .fade import cancel_restore, hue_moves, light_lock
from ...core.adapter import Adapter
from ...core.models import EntityResult, Request, Status, Target
from ...core.readback import read_back
from ...core.scope import AdapterScope, labs

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class _Halted:
    """What a halted light's read needs: where to read, and the RemainingTime paths its node holds."""

    client: object
    node_id: int
    ep_id: int
    paths: list[str]


class MatterStop(Adapter[Request]):
    """Level Stop to each light, plus StopMoveStep on one with a Color Control server, always: with nothing moving
    they change nothing, and no state of ours says what a light was told (a saturation move isn't tracked).

    The two sends go out together, first, so a stop doesn't overshoot by a read's round trip, and end the light's hue
    cycle. They hold the light's lock (fade.light_lock) so they can't slip between a move's read and its send.

    The read-back is one read, in a slot, of OnOff and the RemainingTime of Level Control and of Color Control, each
    when the node's attribute cache holds it. A light that reads off is UNCHANGED with off, its pending soft-off
    restore, if any, still running (a soft off that finished before the stop). One that reads on has the restore
    cancelled, so a halted soft off stays on at the halt level. Then a RemainingTime read above 0 is SENT with
    still_fading; every one held reading 0 is CONFIRMED; a light with none held, or none read as an int, is SENT with
    halt_not_reported; a read that failed is SENT with readback_failed.
    """

    action: ClassVar[str] = "stop"
    integration: ClassVar[str] = "matter"
    scope: ClassVar[AdapterScope] = AdapterScope(
        domains=labs(Platform.LIGHT), capabilities=LIGHT_ACTIONS, confirmable=True
    )

    def supports(self, hass: HomeAssistant, request: Request, target: Target) -> str | None:
        return super().supports(hass, request, target) or light_reason(hass, target)

    async def execute(self, hass: HomeAssistant, request: Request, targets: list[Target]) -> list[EntityResult]:
        halted: dict[str, _Halted] = {}

        async def halt(target: Target) -> EntityResult:
            node_id = node_id_from_unique_id(target.entry.unique_id)
            ep_id = onoff_endpoint(target.entry.unique_id)
            client = matter_client(hass, target.entry.config_entry_id)  # supports() refused the targets without one
            node = node_for(hass, target)
            sends = [self._send(client, target, node_id, ep_id, "LevelControl", "Stop")]
            cached = node.node_data.attributes
            paths = [level_remaining_time_path(ep_id)]
            if has_color(node, ep_id):
                sends.append(self._send(client, target, node_id, ep_id, "ColorControl", "StopMoveStep"))
                paths.append(color_remaining_time_path(ep_id))
            paths = [path for path in paths if path in cached]
            await asyncio.gather(*sends)
            hue_moves(hass).discard(target.entity_id)
            halted[target.reported_id] = _Halted(client, node_id, ep_id, paths)
            return self.result(target, Status.SENT)  # replaced by the read-back's result below

        results = await self.gather(hass, targets, halt, hold=lambda target: light_lock(hass, target))
        if not halted:
            return results  # every light's send failed
        confirmed = await asyncio.gather(
            *(
                self._read_back(hass, target, halted[target.reported_id])
                for target in targets
                if target.reported_id in halted
            )
        )
        by_id = {result.entity_id: result for result in confirmed}
        return [by_id.get(result.entity_id, result) for result in results]

    async def _send(self, client: object, target: Target, node_id: int, ep_id: int, cluster: str, command: str) -> None:
        _LOGGER.debug("%s: sending matter %s.%s %s", target.reported_id, cluster, command, NO_OVERRIDE)
        await client.send_device_command(
            node_id=node_id, endpoint_id=ep_id, command=make_command(cluster, command, **NO_OVERRIDE)
        )

    async def _read(self, hass: HomeAssistant, light: _Halted) -> dict[str, object]:
        """OnOff and the held RemainingTime attributes, together, in a slot."""
        paths = [onoff_attr_path(light.ep_id), *light.paths]
        async with self.slot(hass):
            values = await asyncio.gather(
                *(light.client.read_attribute(node_id=light.node_id, attribute_path=path) for path in paths)
            )
            return {path: value.get(path) for path, value in zip(paths, values, strict=True)}

    async def _read_back(self, hass: HomeAssistant, target: Target, light: _Halted) -> EntityResult:
        async def read(_: Target) -> dict[str, object]:
            held = await self._read(hass, light)
            # An on light halts where it is; an off light's soft-off restore, if any, still runs.
            if held[onoff_attr_path(light.ep_id)] is True:
                cancel_restore(hass, target.entity_id)
            return held

        def judge(held: dict[str, object]) -> EntityResult:
            if held[onoff_attr_path(light.ep_id)] is not True:
                return self.result(target, Status.UNCHANGED, detail="off")
            # bool is an int: a True is no RemainingTime.
            remaining = [held[path] for path in light.paths if type(held[path]) is int]
            if any(value > 0 for value in remaining):
                _LOGGER.debug("%s: still moving after the stop: read %s", target.reported_id, held)
                return self.result(target, Status.SENT, detail="still_fading")
            if remaining and len(remaining) == len(light.paths):
                return self.result(target, Status.CONFIRMED)
            return self.result(target, Status.SENT, detail="halt_not_reported")

        return await read_back(self, target, read, judge)
