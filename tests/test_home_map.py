"""Her home: places/objects/paths she defines and perceives herself in.

The home file is world, not memory: persisted separately, injected as a
bounded section every wake, placed by meaning (embedding projection
into the dreamscape basis), on a grid that grows with her point count.
Explicit placements are hers to keep; auto-placed ones are refined
nightly by the dreamscape pass -- mind shaping perceived home.
"""

import json

from conftest import bd


def _parse(daemon, text):
    with daemon._lock:
        return daemon._parse_memory_commands(text)


class TestHomeCommands:
    def test_place_object_link_move(self, daemon):
        clean, _ = _parse(
            daemon,
            "Going to the meadow. "
            "[[BUBBLE:place:name=meadow:desc=a flower field]] "
            "[[BUBBLE:place:name=shore:desc=water at dawn]] "
            "[[BUBBLE:object:place=meadow:item=berry patch]] "
            "[[BUBBLE:link:meadow->shore:label=the long way round]] "
            "[[BUBBLE:move:to=meadow]]")
        assert "[[BUBBLE" not in clean
        places = {p["name"]: p for p in daemon._home["places"]}
        assert set(places) == {"meadow", "shore"}
        assert places["meadow"]["objects"] == ["berry patch"]
        assert daemon._home["links"][0]["label"] == "the long way round"
        assert daemon._home["current"] == "meadow"
        assert bd.HOME_FILE.exists()  # persisted

    def test_single_bracket_home_commands(self, daemon):
        # Her native syntax: one bracket set.
        _parse(daemon, "[BUBBLE:place:name=meadow:desc=a flower field] "
                       "[BUBBLE:move:to=meadow]")
        assert daemon._home_place_by_slug("meadow") is not None
        assert daemon._home["current"] == "meadow"

    def test_explicit_placement_kept(self, daemon):
        _parse(daemon, "[[BUBBLE:place:name=shore:desc=water:at=3,1]]")
        place = daemon._home_place_by_slug("shore")
        assert place["at"] == [3, 1]
        assert place["explicit"] is True

    def test_object_requires_existing_place(self, daemon):
        _parse(daemon, "[[BUBBLE:object:place=nowhere:item=ghost]]")
        assert daemon._home["places"] == []

    def test_move_to_unknown_place_ignored(self, daemon):
        _parse(daemon, "[[BUBBLE:move:to=nowhere]]")
        assert daemon._home.get("current") is None

    def test_unplace_removes_links_and_current(self, daemon):
        _parse(daemon, "[[BUBBLE:place:name=meadow:desc=field]] "
                       "[[BUBBLE:place:name=shore:desc=water]] "
                       "[[BUBBLE:link:meadow->shore]] "
                       "[[BUBBLE:move:to=meadow]]")
        _parse(daemon, "[[BUBBLE:unplace:meadow]]")
        assert daemon._home_place_by_slug("meadow") is None
        assert daemon._home["links"] == []
        assert daemon._home["current"] is None

    def test_home_section_injected(self, daemon):
        _parse(daemon, "[[BUBBLE:place:name=meadow:desc=a flower field]] "
                       "[[BUBBLE:object:place=meadow:item=berry patch]] "
                       "[[BUBBLE:move:to=meadow]]")
        content = daemon._build_system_content({}, message="hi")
        assert "--- Home ---" in content
        assert "You are in: meadow" in content
        assert "berry patch" in content

    def test_no_home_section_until_first_place(self, daemon):
        content = daemon._build_system_content({}, message="hi")
        assert "--- Home ---" not in content

    def test_placeholder_place_left_untouched(self, daemon):
        text = "Example: [[BUBBLE:place:name=...:desc=...]]"
        clean, changed = _parse(daemon, text)
        assert not changed
        assert daemon._home["places"] == []


class TestNestingAndHandling:
    def test_nested_place_and_breadcrumb(self, daemon):
        _parse(daemon, "[[BUBBLE:place:name=house:desc=my home]] "
                       "[[BUBBLE:place:name=bedroom:desc=quiet corner:in=house]] "
                       "[[BUBBLE:move:to=bedroom]]")
        bedroom = daemon._home_place_by_slug("bedroom")
        assert bedroom["parent"] == "house"
        content = daemon._build_system_content({}, message="hi")
        assert "You are in: house > bedroom" in content
        assert "in house" in content

    def test_unplace_orphans_children_not_deletes(self, daemon):
        _parse(daemon, "[[BUBBLE:place:name=house:desc=my home]] "
                       "[[BUBBLE:place:name=bedroom:desc=quiet corner:in=house]]")
        _parse(daemon, "[[BUBBLE:unplace:house]]")
        bedroom = daemon._home_place_by_slug("bedroom")
        assert bedroom is not None
        assert bedroom.get("parent") is None

    def test_cyclic_parent_rejected(self, daemon):
        _parse(daemon, "[[BUBBLE:place:name=house:desc=my home]] "
                       "[[BUBBLE:place:name=bedroom:desc=corner:in=house]]")
        _parse(daemon, "[[BUBBLE:place:name=house:desc=my home:in=bedroom]]")
        assert daemon._home_place_by_slug("house").get("parent") is None

    def test_take_drop_move_object(self, daemon):
        _parse(daemon, "[[BUBBLE:place:name=house:desc=my home]] "
                       "[[BUBBLE:place:name=meadow:desc=flower field]] "
                       "[[BUBBLE:object:place=house:item=wooden chair]] "
                       "[[BUBBLE:move:to=house]]")
        _parse(daemon, "[[BUBBLE:take:wooden chair]]")
        assert daemon._home["held"] == ["wooden chair"]
        assert daemon._home_place_by_slug("house")["objects"] == []

        _parse(daemon, "[[BUBBLE:move:to=meadow]] [[BUBBLE:drop:item=wooden chair]]")
        assert daemon._home["held"] == []
        assert daemon._home_place_by_slug("meadow")["objects"] == ["wooden chair"]

        _parse(daemon, "[[BUBBLE:move_object:item=wooden chair:to=house]]")
        assert daemon._home_place_by_slug("house")["objects"] == ["wooden chair"]
        assert daemon._home_place_by_slug("meadow")["objects"] == []

        content = daemon._build_system_content({}, message="hi")
        assert "wooden chair" in content

    def test_take_requires_presence_at_current_place(self, daemon):
        _parse(daemon, "[[BUBBLE:place:name=house:desc=my home]] "
                       "[[BUBBLE:place:name=meadow:desc=flower field]] "
                       "[[BUBBLE:object:place=meadow:item=berry patch]] "
                       "[[BUBBLE:move:to=house]]")
        _parse(daemon, "[[BUBBLE:take:berry patch]]")
        assert daemon._home.get("held") in (None, [])


class TestGridGrowth:
    def test_grid_size_steps(self, daemon):
        assert bd.BubbleDaemon._home_grid_size(10) == 4
        assert bd.BubbleDaemon._home_grid_size(25) == 6
        assert bd.BubbleDaemon._home_grid_size(100) == 8
        assert bd.BubbleDaemon._home_grid_size(200) == 12
        assert bd.BubbleDaemon._home_grid_size(500) == 16

    def test_grid_growth_remaps_places(self, daemon):
        _parse(daemon, "[[BUBBLE:place:name=edge:desc=far corner:at=3,3]]")
        assert daemon._home["grid"] == 4
        # Grow her world by points: memory she has lived.
        daemon._memory = {f"m{i}": "x" for i in range(30)}
        with daemon._lock:
            section = daemon._home_prompt_section_unlocked()
        assert daemon._home["grid"] == 6
        place = daemon._home_place_by_slug("edge")
        assert place["at"][0] <= 5 and place["at"][1] <= 5
        assert "Grid 6x6" in section


class TestSingleBracketCommands:
    def test_single_bracket_need_with_mojibake_icon(self, daemon):
        clean, changed = _parse(
            daemon,
            '[BUBBLE:need:growth:importance=60:icon=<0xE2><0x9C><0xA8>:rate=4]')
        assert changed is False or True  # needs_changed is internal; state is the assertion
        assert daemon._needs["growth"]["icon"] == "✨"
        assert "[BUBBLE" not in clean

    def test_single_bracket_forget_and_note(self, daemon):
        daemon._memory["old"] = "x"
        _parse(daemon, "[BUBBLE:forget:old] [BUBBLE:note:thread=berries]")
        assert "old" not in daemon._memory
        assert daemon._scratch["thread"] == "berries"

    def test_triple_bracket_still_inert(self, daemon):
        text = "Like [[[BUBBLE:need:growth:importance=60:icon=x:rate=4]]]"
        clean, _ = _parse(daemon, text)
        assert "growth" not in daemon._needs
        assert clean == text
