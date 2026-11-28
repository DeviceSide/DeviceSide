"""scripts/gen_features.py: icons from scopes, groups, the row intersection, NO_PATH, icon links, its failures, the
stale check."""

from types import SimpleNamespace

import pytest
from homeassistant.const import Platform

from custom_components.deviceside.core.scope import AdapterScope, NotBuilt, documented, labs, verified
from scripts import gen_features as gf

LIGHT = '<img src="https://raw.githubusercontent.com/DeviceSide/DeviceSide/main/docs/icons/light.svg"'
SWITCH = "/switch.svg"
KEYS = ("zigbee2mqtt", "zha", "shelly", "hue", "matter")  # the real bundles; CARD_ORDER is patched to this order
GROUP = "/group.svg"


REAL_CARD_ORDER = gf.CARD_ORDER


@pytest.fixture(autouse=True)
def card_order(monkeypatch):
    monkeypatch.setattr(gf, "CARD_ORDER", KEYS)


RIDE = SimpleNamespace(rides=SimpleNamespace(action="set_attributes", domain="scene", integration="homeassistant"))


class FakeRegistry:
    def __init__(self, *adapters, expand=(), classes=None, actions=None):
        classes = classes or {}
        self.actions = actions or {}
        self._adapters = adapters
        self.integrations = {
            key: SimpleNamespace(expand_group=(len if key in expand else None), classes=classes.get(key, {}))
            for key in KEYS
        }

    def matrix(self):
        yield "stop", "hue", None
        for adapter in self._adapters:
            yield adapter.action, adapter.integration, adapter


def adapter(integration, action, **scope):
    return SimpleNamespace(integration=integration, action=action, scope=AdapterScope(**scope))


def every_row(integration="shelly", **scope):
    """An adapter for every action the table names, so no row fails as renamed."""
    actions = {action for *_, row in gf.FEATURES for action in row}
    return [adapter(integration, action, **scope) for action in sorted(actions)]


@pytest.fixture
def no_blockers(monkeypatch):
    monkeypatch.setattr(gf, "NO_PATH", set())


def headings():
    """The page's own legend headings, so a test page passes the anchor check."""
    return "## Tested devices\n## Native groups\n## Levels of proof\n"


def row(text, label):
    return next(line for line in text.splitlines() if line.startswith(f"| [{label}]"))


def cells(text, label):
    return row(text, label).split(" | ")[1:]


def test_domains_show_at_any_level_and_group_follows_native_groups_or_expand_group(no_blockers):
    registry = FakeRegistry(expand={"zha"})
    zha = adapter("zha", "stop", domains=verified("light"))
    z2m = adapter("zigbee2mqtt", "stop", domains=verified("light"), native_groups=True)
    matter = adapter("matter", "stop", domains=verified("switch") | documented("light"))
    documented_light = adapter("matter", "stop", domains=documented("light"))
    assert gf.keys(zha, registry) == {"light", "group"}
    assert gf.keys(z2m, registry) == {"light", "group"}
    assert gf.keys(matter, registry) == {"light", "switch"}
    assert gf.keys(documented_light, registry) == {"light"}


def test_a_domain_is_live_only_where_a_non_labs_class_can_be_on_it(no_blockers):
    """Matter's Turn on with timer: the switch-only WiZ plug is Verified, and every class that can be a light is
    in Labs, so the light icon stays grey."""
    registry = FakeRegistry(
        classes={
            "matter": {
                "wiz_plug": frozenset({Platform.SWITCH}),
                "other": frozenset({Platform.LIGHT, Platform.SWITCH}),
            }
        }
    )
    scope = {
        "domains": verified("switch") | documented("light"),
        "capabilities": verified("wiz_plug") | labs("other"),
    }
    assert gf.keys(adapter("matter", "turn_on_for", **scope), registry) == {"switch"}
    assert gf.keys(adapter("matter", "turn_on_for", **scope), registry, labs=True) == {"light", "switch"}
    on_light = {**scope, "capabilities": verified("wiz_plug") | verified("other", domains={"light"})}
    assert gf.keys(adapter("matter", "turn_on_for", **on_light), registry) == {"switch", "light"}


def test_a_flagged_adapter_shows_no_icon_until_the_option_is_on(no_blockers):
    """Every domain in Labs gates the whole adapter at runtime, as a Labs item is gated."""
    registry = FakeRegistry(expand={"zha"})
    flagged = adapter("zha", "stop", domains=labs("light"))
    assert gf.keys(flagged, registry) == set()
    assert gf.keys(flagged, registry, labs=True) == {"light", "group"}


def test_a_labs_domain_shows_no_icon_and_takes_its_group_with_it(no_blockers):
    """The table shows what works with the Labs option off."""
    registry = FakeRegistry(expand={"zha"})
    assert gf.keys(adapter("zha", "stop", domains=verified("light") | labs("switch")), registry) == {
        "light",
        "group",
    }
    assert gf.keys(adapter("zha", "stop", domains=labs("light")), registry) == set()


SHELLY_CLASSES = {"shelly": dict.fromkeys(("Light", "CCT", "RGBCCT"), frozenset({Platform.LIGHT}))}


def test_capabilities_that_are_all_labs_show_no_icon(no_blockers):
    registry = FakeRegistry(classes=SHELLY_CLASSES)
    assert gf.keys(adapter("shelly", "stop", capabilities=labs("Light", "CCT")), registry) == set()
    assert gf.keys(adapter("shelly", "stop", capabilities=verified("RGBCCT") | labs("Light")), registry) == {"light"}


def test_a_domain_whose_every_class_is_refused_shows_no_icon_even_with_the_option_on(no_blockers):
    """ZHA's Turn on with timer: the scope keeps switch, so a plug is refused with its reason, but serves no class
    there, so no icon offers it (core/registry.py, served_domains)."""
    registry = FakeRegistry(classes={"zha": {"other": frozenset({Platform.LIGHT, Platform.SWITCH})}})
    on_switches = NotBuilt("It ignores the timer", "https://example.com/source", domains=frozenset({"switch"}))
    zha = adapter(
        "zha",
        "turn_on_for",
        domains=verified("light") | labs("switch"),
        capabilities=labs("other"),
        not_built={"other": on_switches},
    )
    assert gf.keys(zha, registry, labs=True) == {"light"}


def test_a_group_needs_the_adapter_to_take_lights(no_blockers):
    registry = FakeRegistry(expand={"hue"})
    assert gf.keys(adapter("hue", "set_scene", domains=verified("scene")), registry) == {"scene"}


def test_an_integration_without_the_action_takes_the_ridden_actions_cell_linked_to_the_scenes_section(no_blockers):
    """Shelly has set_attributes and no set_scene: its Set scene cell is set_attributes's, linking where HA scenes are
    explained. Hue keeps its own scene adapter's cell and its page link; the row above is untouched."""
    adapters = [a for a in every_row(domains=verified("light")) if a.action != "set_scene"]
    adapters.append(adapter("hue", "set_scene", domains=verified("scene")))
    registry = FakeRegistry(*adapters, actions={"set_scene": RIDE})
    text = gf.generate(registry)
    shelly, hue = cells(text, "Set scene without turning on")[2:4]
    assert LIGHT in shelly and "docs/integrations.md#home-assistant-scenes" in shelly
    assert "/scene.svg" in hue and "integrations/hue/index.md" in hue and "home-assistant-scenes" not in hue
    assert "home-assistant-scenes" not in cells(text, "Set brightness, color or CT<br>without turning on")[2]
    assert gf.built(registry)["Set scene without turning on", "shelly"] == {"light"}
    assert gf.ridden(registry, gf.integration_columns(registry)) >= {("Set scene without turning on", "shelly")}


def test_an_integration_with_neither_action_takes_nothing(no_blockers):
    adapters = [a for a in every_row(domains=verified("light")) if a.action not in ("set_scene", "set_attributes")]
    adapters.append(adapter("hue", "set_scene", domains=verified("scene")))
    adapters.append(adapter("hue", "set_attributes", domains=verified("light")))
    registry = FakeRegistry(*adapters, actions={"set_scene": RIDE})
    assert cells(gf.generate(registry), "Set scene without turning on")[2] == ""


def test_a_cell_is_the_intersection_across_its_rows_actions(no_blockers):
    adapters = every_row(domains=verified("light", "switch"))
    # Smooth dimming needs stop too; a light-only stop narrows the cell to light.
    adapters = [a for a in adapters if a.action != "stop"] + [adapter("shelly", "stop", domains=verified("light"))]
    text = gf.generate(FakeRegistry(*adapters))
    dimming = cells(text, "Smooth dimming")[2]
    assert LIGHT in dimming and SWITCH not in dimming
    assert SWITCH in cells(text, "Turn on with timer")[2]


def test_a_missing_action_on_an_integration_empties_its_cell(no_blockers):
    adapters = every_row(domains=verified("light")) + [adapter("zha", "raise_brightness")]
    assert cells(gf.generate(FakeRegistry(*adapters)), "Smooth dimming")[0] == ""


def test_icons_keep_a_fixed_order_with_alt_and_title(no_blockers):
    text = gf.generate(FakeRegistry(*every_row(domains=verified("switch", "light"), native_groups=True)))
    cell = cells(text, "Get attributes")[2]
    assert cell.index(LIGHT) < cell.index(SWITCH) < cell.index(GROUP)
    assert 'alt="native group" title="native group"' in cell


def test_no_path_renders_one_prohibited_sign(monkeypatch):
    monkeypatch.setattr(gf, "NO_PATH", {("Turn off with timer", "hue")})
    cell = cells(gf.generate(FakeRegistry(*every_row())), "Turn off with timer")[3]
    assert cell.count("<img") == 1 and "/no.svg" in cell
    assert 'alt="not possible"' in cell


def test_a_blocked_cell_with_anything_built_fails(monkeypatch):
    monkeypatch.setattr(gf, "NO_PATH", {("Turn off with timer", "shelly")})
    with pytest.raises(SystemExit, match="Turn off with timer on Shelly: light, switch is built, so not impossible"):
        gf.generate(FakeRegistry(*every_row(domains=verified("light", "switch"))))


def test_a_blocked_cell_with_one_key_built_fails(monkeypatch):
    monkeypatch.setattr(gf, "NO_PATH", {("Get attributes", "shelly")})
    with pytest.raises(SystemExit, match="switch is built, so not impossible"):
        gf.generate(FakeRegistry(*every_row(domains=labs("switch"))))


def test_a_no_path_entry_naming_no_row_fails(monkeypatch):
    monkeypatch.setattr(gf, "NO_PATH", {("Teleport", "hue")})
    with pytest.raises(SystemExit, match="names no row or column"):
        gf.generate(FakeRegistry(*every_row()))


def test_slugs_match_githubs_anchors():
    assert gf.slug(" Auto-off (aka inching) and auto-on") == "auto-off-aka-inching-and-auto-on"
    assert gf.slug("Set brightness, color temperature or color without turning on") == (
        "set-brightness-color-temperature-or-color-without-turning-on"
    )


def test_a_row_linking_to_no_heading_fails(tmp_path, monkeypatch, no_blockers):
    readme = tmp_path / "README.md"
    readme.write_text("# x\n\n## Smooth dimming\n")
    monkeypatch.setattr(gf, "README", readme)
    page = tmp_path / "page.md"
    page.write_text(f"# x\n\n{gf.START}\n{gf.END}\n")
    with pytest.raises(SystemExit, match="README.md has no heading for .*#turn-on-with-timer"):
        gf.main(["--check"], FakeRegistry(*every_row()), page)


def test_an_action_with_no_adapter_anywhere_fails(no_blockers):
    adapters = [a for a in every_row() if a.action != "set_scene"]
    with pytest.raises(SystemExit, match="no adapter anywhere for set_scene"):
        gf.generate(FakeRegistry(*adapters))


def test_an_integration_without_a_bundle_fails_naming_the_file(no_blockers):
    with pytest.raises(SystemExit, match="no docs/integrations/tuya/devices.yaml; add the tuya bundle"):
        gf.generate(FakeRegistry(*every_row(), adapter("tuya", "stop")))


def test_columns_follow_card_order_and_need_a_label_and_a_place_in_it(tmp_path, monkeypatch):
    monkeypatch.setattr(gf, "BUNDLES", tmp_path)
    monkeypatch.setattr(gf, "CARD_ORDER", ("b", "a", "c"))
    for key, text in (("b", "column: B\n"), ("a", "column: A\n"), ("c", "x: 1\n"), ("d", "column: D\n")):
        (tmp_path / key).mkdir()
        (tmp_path / key / "devices.yaml").write_text(text)
    assert gf.columns(["a", "b"]) == {"b": "B", "a": "A"}
    assert list(gf.columns(["a", "b"])) == ["b", "a"]
    with pytest.raises(SystemExit, match="needs a column"):
        gf.columns(["c"])
    with pytest.raises(SystemExit, match="d is not in CARD_ORDER"):
        gf.columns(["d"])


def test_the_page_needs_its_markers(tmp_path, no_blockers):
    page = tmp_path / "page.md"
    page.write_text("# x\n")
    with pytest.raises(SystemExit, match="needs one"):
        gf.main(["--check"], FakeRegistry(*every_row()), page)


def test_check_fails_on_a_stale_table_until_it_is_regenerated(tmp_path, capsys, no_blockers):
    readme = tmp_path / "page.md"
    readme.write_text(f"# x\n\n{gf.START}\nold\n{gf.END}\n\nafter\n{headings()}")
    registry = FakeRegistry(*every_row())
    assert gf.main(["--check"], registry, readme) == 1
    assert "out of date" in capsys.readouterr().err
    assert gf.main([], registry, readme) == 0
    assert gf.main(["--check"], registry, readme) == 0
    text = readme.read_text()
    assert text.startswith("# x\n\n<!-- features:start -->")
    assert text.endswith(f"<!-- features:end -->\n\nafter\n{headings()}")
    assert "old" not in text


def test_the_checked_in_table_matches_the_real_adapters(monkeypatch):
    """The table is generated from the scopes: run the real check so local pytest catches a scope that drifts it."""
    monkeypatch.setattr(gf, "CARD_ORDER", REAL_CARD_ORDER)
    assert gf.main(["--check"]) == 0


def test_a_labs_domain_shows_a_grey_icon_after_the_amber_ones(no_blockers):
    adapters = every_row(domains=verified("light") | labs("switch"))
    cell = cells(gf.generate(FakeRegistry(*adapters)), "Get attributes")[2]
    assert cell.index(LIGHT) < cell.index("/switch-grey.svg")
    assert SWITCH not in cell and 'alt="switch: Labs"' in cell


def test_all_labs_capabilities_show_grey(no_blockers):
    adapters = every_row(capabilities=labs("Light"))
    cell = cells(gf.generate(FakeRegistry(*adapters, classes=SHELLY_CLASSES)), "Get attributes")[2]
    assert "/light-grey.svg" in cell and LIGHT not in cell


DOCS = "https://github.com/DeviceSide/DeviceSide/blob/main/docs/"


def test_repeated_headings_get_githubs_numbered_anchors():
    text = "# Doc\n## Shelly\n### Get attributes\n## ZHA\n### Get attributes\n### Auto-off/on\n"
    assert gf.anchors(text) == {"doc", "shelly", "get-attributes", "zha", "get-attributes-1", "auto-offon"}


def test_a_cells_icons_link_to_the_features_section_of_the_integrations_page_or_else_the_page(monkeypatch):
    monkeypatch.setattr(gf, "NO_PATH", {("Turn off with timer", "zigbee2mqtt")})
    text = gf.generate(
        FakeRegistry(
            *every_row(domains=verified("light")),
            *every_row("matter", domains=verified("light")),
            *(
                adapter("zigbee2mqtt", action, domains=verified("light"))
                for action in ("raise_brightness", "lower_brightness", "stop")
            ),
        )
    )
    shelly = cells(text, "Get attributes")[2]
    assert shelly.startswith(f'<a href="{DOCS}integrations/shelly/index.md#get-attributes"><img ')
    matter = cells(text, "Get attributes")[4]
    assert f'href="{DOCS}integrations/matter/index.md#get-attributes"' in matter
    assert f'href="{DOCS}integrations/matter/index.md#smooth-dimming"' in cells(text, "Smooth dimming")[4]
    # The Zigbee2MQTT page has no smooth dimming section, so its cell links to the page.
    assert f'href="{DOCS}integrations/zigbee2mqtt/index.md"><img ' in cells(text, "Smooth dimming")[0]
    blocked = cells(text, "Turn off with timer")[0]
    assert blocked.startswith(f'<a href="{DOCS}integrations.md#what-cant-be-done-and-why"><img ')
    assert "/no.svg" in blocked


def test_a_prohibited_sign_links_to_why(monkeypatch):
    monkeypatch.setattr(gf, "NO_PATH", {("Smooth dimming", "hue")})
    cell = cells(gf.generate(FakeRegistry(*every_row())), "Smooth dimming")[3]
    assert cell.startswith(f'<a href="{DOCS}integrations.md#what-cant-be-done-and-why"><img ')
    assert cell.count("<img") == 1


def test_a_missing_why_section_fails(monkeypatch, no_blockers):
    monkeypatch.setattr(gf, "IMPOSSIBLE", "nowhere")
    with pytest.raises(SystemExit, match="no heading for #nowhere; fix IMPOSSIBLE"):
        gf.generate(FakeRegistry(*every_row()))


def test_an_integration_without_a_user_page_fails(tmp_path, monkeypatch, no_blockers):
    monkeypatch.setattr(gf, "BUNDLES", tmp_path)
    for key in KEYS:
        (tmp_path / key).mkdir()
        (tmp_path / key / "devices.yaml").write_text(f"column: {key}\n")
    monkeypatch.setattr(gf, "page", lambda key: f"docs/integrations/{key}/missing.md")
    with pytest.raises(
        SystemExit, match="no docs/integrations/zigbee2mqtt/missing.md; add the zigbee2mqtt bundle's user page"
    ):
        gf.generate(FakeRegistry(*every_row()))


def test_every_legend_icon_links_to_its_heading(no_blockers):
    legend = gf.generate(FakeRegistry(*every_row())).split("\n")[-3]
    assert legend.count("<a href=") == 7
    assert f'<a href="{DOCS.removesuffix("docs/")}README.md#set-scene-without-turning-on">' in legend
    assert '<a href="#levels-of-proof">' in legend
    assert f'<a href="{DOCS}integrations.md#what-cant-be-done-and-why">' in legend


def test_a_legend_link_to_no_heading_fails(tmp_path, monkeypatch, no_blockers):
    monkeypatch.setattr(gf, "LEGEND", ((("no",), "not possible", "x", "docs/design.md", "nowhere"),))
    readme = tmp_path / "page.md"
    readme.write_text(f"# x\n\n{gf.START}\n{gf.END}\n")
    with pytest.raises(SystemExit, match="docs/design.md has no heading for #nowhere"):
        gf.main(["--check"], FakeRegistry(*every_row()), readme)


def test_the_real_zha_turn_off_with_timer_cell_is_blank_z2m_s_served_and_matter_and_hue_are_marked(monkeypatch):
    """Tuya may support it on Zigbee (docs/integrations.md), so only whole-integration impossibilities get the sign;
    Zigbee2MQTT serves it on Tuya's datapoint countdown, in Labs."""
    monkeypatch.setattr(gf, "CARD_ORDER", REAL_CARD_ORDER)
    text = gf.generate(gf.AdapterRegistry.discover())
    z2m, zha, matter, shelly, hue = cells(text, "Turn off with timer")[:5]
    assert zha.strip() == ""
    assert "/no.svg" not in z2m and "light: Labs" in z2m and "switch: Labs" in z2m
    assert "/no.svg" in hue and "/no.svg" in matter and "/no.svg" not in shelly
    assert ("Turn off with timer", "zha") not in gf.NO_PATH and ("Turn off with timer", "zigbee2mqtt") not in gf.NO_PATH
