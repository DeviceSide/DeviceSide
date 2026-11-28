from typing import ClassVar

from .timed import TpLinkTimed
from ...core.models import TimedRequest


class TpLinkTurnOffFor(TpLinkTimed[TimedRequest]):
    """Switch off, then the device's own countdown switches it back on after the duration (timed.py)."""

    action: ClassVar[str] = "turn_off_for"
    integration: ClassVar[str] = "tplink"
    turns_on: ClassVar[bool] = False
