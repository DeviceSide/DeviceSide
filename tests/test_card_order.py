"""The README cards, the feature table and the coverage view list integrations in registry.CARD_ORDER, so it names
every registered integration exactly once and nothing else."""

from collections import Counter

from custom_components.deviceside.core.registry import CARD_ORDER, AdapterRegistry
from scripts.check_release import adapters


def test_the_card_order_names_every_registered_integration_once():
    registry = AdapterRegistry.discover()
    registered = {*registry.integrations, *(adapter.integration for _, adapter in adapters(registry))}

    assert set(Counter(CARD_ORDER).values()) == {1}
    assert set(CARD_ORDER) == registered
