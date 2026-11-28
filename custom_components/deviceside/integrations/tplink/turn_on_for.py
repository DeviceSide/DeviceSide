from typing import ClassVar

from .timed import TpLinkTimed
from ...actions.turn_on_for import TurnOnForRequest


class TpLinkTurnOnFor(TpLinkTimed[TurnOnForRequest]):
    """Switch on, then the device's own countdown switches it off after the duration (timed.py)."""

    action: ClassVar[str] = "turn_on_for"
    integration: ClassVar[str] = "tplink"
    turns_on: ClassVar[bool] = True
