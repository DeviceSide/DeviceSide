"""TP-Link (Kasa and Tapo) over the core tplink integration's python-kasa device objects."""

from .addressing import capability
from .classes import CLASSES
from .get_attributes import TpLinkGetAttributes
from .turn_off_for import TpLinkTurnOffFor
from .turn_on_for import TpLinkTurnOnFor
from ...core.scope import IntegrationInfo

INTEGRATION = IntegrationInfo(
    key="tplink",
    title="TP-Link",
    ha_domain="tplink",
    maintainers=("jasonmx",),
    capability=capability,
    classes=CLASSES,
    max_concurrency=4,
)

ADAPTERS = [TpLinkGetAttributes, TpLinkTurnOffFor, TpLinkTurnOnFor]
