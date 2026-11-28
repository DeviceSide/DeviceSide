from typing import ClassVar

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .addressing import unsupported_reason
from .classes import IOT_LIGHT, IOT_LIGHT_NOT_BUILT, TIMER_CAPABILITIES
from .protocol import TIMER_FAILED_CONSEQUENCE, TIMER_LIMITS, set_with_timer, target_lock
from ...actions.turn_on_for import TurnOnForRequest
from ...core.adapter import Adapter
from ...core.models import EntityResult, Target
from ...core.scope import AdapterScope, verified


class TpLinkTurnOnFor(Adapter[TurnOnForRequest]):
    """Switch on, then the device's own countdown switches it off after the duration.

    Three calls per target, held together: the switch, the rule clear, the rule add, then one read-back (protocol.py).
    No light fields: the device comes on at its last state."""

    action: ClassVar[str] = "turn_on_for"
    integration: ClassVar[str] = "tplink"
    scope: ClassVar[AdapterScope] = AdapterScope(
        domains=verified(Platform.LIGHT, Platform.SWITCH),
        duration=TIMER_LIMITS,
        capabilities=TIMER_CAPABILITIES,
        # A call to a Kasa bulb or dimmer would harm it: its countdown namespace isn't known.
        not_built={IOT_LIGHT: IOT_LIGHT_NOT_BUILT},
        confirmable=True,
    )

    @property
    def consequence(self) -> str:
        return TIMER_FAILED_CONSEQUENCE

    def supports(self, hass: HomeAssistant, request: TurnOnForRequest, target: Target) -> str | None:
        return super().supports(hass, request, target) or unsupported_reason(target)

    async def execute(
        self, hass: HomeAssistant, request: TurnOnForRequest, targets: list[Target]
    ) -> list[EntityResult]:
        return await self.gather(
            hass,
            targets,
            lambda target: set_with_timer(self, target, True, request.duration_s),
            hold=lambda target: target_lock(hass, target),
        )
