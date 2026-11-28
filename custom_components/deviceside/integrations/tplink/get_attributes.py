"""TP-Link get_attributes: the device's running countdown as the shared `timer` row, from one read of its rules."""

from typing import ClassVar

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .addressing import unsupported_reason
from .classes import TIMER_CAPABILITIES
from .protocol import Held, read_held
from ...core.adapter import Adapter
from ...core.models import EntityResult, Request, Status, Target
from ...core.scope import AdapterScope, verified
from ...core.timer import timer_row


def timer_attributes(held: Held, now) -> dict:
    """The row of one read: a `timer` for the running rule, nothing when none runs. A spent rule (enable 0) is
    never in `held.rules`, and the device holds one rule at most, so the first is the one."""
    if not held.rules:
        return {}
    rule = held.rules[0]
    return {"timer": timer_row("on" if rule.turns_on else "off", rule.remain_s, now)}


class TpLinkGetAttributes(Adapter[Request]):
    """One read per target (the rules and the state, in one request): a device error raises, so it comes back
    rejected. A target with no running rule is confirmed with an empty row."""

    action: ClassVar[str] = "get_attributes"
    integration: ClassVar[str] = "tplink"
    # A read serves what the timer actions do, class and domain both (registry.check_queries).
    scope: ClassVar[AdapterScope] = AdapterScope(
        domains=verified(Platform.LIGHT, Platform.SWITCH),
        capabilities=TIMER_CAPABILITIES,
        confirmable=True,
    )

    def supports(self, hass: HomeAssistant, request: Request, target: Target) -> str | None:
        return super().supports(hass, request, target) or unsupported_reason(target)

    async def execute(self, hass: HomeAssistant, request: Request, targets: list[Target]) -> list[EntityResult]:
        async def read(target: Target) -> EntityResult:
            held = await read_held(target)
            return self.result(target, Status.CONFIRMED, data=timer_attributes(held, dt_util.utcnow()))

        return await self.gather(hass, targets, read)
