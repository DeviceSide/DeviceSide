from custom_components.deviceside.core.resolver import resolve
from custom_components.deviceside.core.runtime import get_runtime
from custom_components.deviceside.integrations.tplink.addressing import device_for
from custom_components.deviceside.integrations.tplink.classes import classify

from ...conftest import call as call_service
from ...conftest import unload_mock_entries

# python-kasa stays out of the test environment on purpose: the integration must load without it.
unload_mock_tplink_entries = unload_mock_entries("tplink")

CONFIRMED = {"status": "confirmed", "integration": "tplink"}
SENT = {"status": "sent", "integration": "tplink"}


async def call(hass, service: str, data: dict, return_response: bool = True):
    """The response, each entry's class checked and left out, so a test states only what its action decides: every
    TP-Link result names the class of the device its entity is (docs/action-behavior.md)."""
    response = await call_service(hass, service, data, return_response)
    for entity_id, entry in (response or {}).items():
        device = device_for(resolve(hass, get_runtime(hass).registry, entity_id))
        assert entry.pop("capability", None) == (classify(device) if device else None), entity_id
    return response
