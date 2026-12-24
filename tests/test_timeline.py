import pytest

from vidgen.assemble import XFADE, plan_timeline

CASES = {
    "single": ([2.0], 0, 0),
    "two": ([2.0, 3.0], 0, 0),
    "intro": ([2.0], 2.5, 0),
    "outro": ([2.0], 0, 2.5),
    "both": ([2.0, 3.0], 2.5, 2.5),
}


def test_single_scene_gets_the_long_tail():
    [slot] = plan_timeline([2.0])
    assert slot["start"] == 0
    assert slot["length"] == pytest.approx(3.3)
    assert slot["voice_at"] == pytest.approx(0.35)


def test_two_scenes_overlap_by_the_crossfade():
    first, second = plan_timeline([2.0, 3.0])
    assert first["start"] == 0
    assert first["length"] == pytest.approx(3.1)
    assert second["start"] == pytest.approx(2.7)
    assert second["length"] == pytest.approx(4.3)
    assert second["voice_at"] == pytest.approx(3.05)
    assert second["start"] + second["length"] == pytest.approx(7.0)


def test_intro_card_precedes_the_scenes():
    intro, scene = plan_timeline([2.0], intro=2.5)
    assert intro["start"] == 0
    assert intro["length"] == pytest.approx(2.9)
    assert intro["card"] == "intro"
    assert scene["start"] == pytest.approx(2.5)
    assert scene["length"] == pytest.approx(3.3)


def test_outro_card_makes_the_last_scene_use_the_crossfade():
    scene, outro = plan_timeline([2.0], outro=2.5)
    assert scene["length"] == pytest.approx(3.1)
    assert outro["start"] == pytest.approx(2.7)
    assert outro["length"] == pytest.approx(2.5)
    assert outro["card"] == "outro"
    assert outro["start"] + outro["length"] == pytest.approx(5.2)


def test_both_cards_wrap_the_scenes_in_order():
    slots = plan_timeline([2.0, 3.0], intro=2.5, outro=2.5)
    assert [s.get("card") for s in slots] == ["intro", None, None, "outro"]
    last = slots[-1]
    # intro 2.9 + scene 3.1 + scene 4.1 (outro follows, so no long tail) + outro 2.5, less 3 overlaps
    assert last["start"] + last["length"] == pytest.approx(2.9 + 3.1 + 4.1 + 2.5 - 3 * XFADE)


def test_zero_length_cards_add_no_slot():
    slots = plan_timeline([2.0, 3.0], intro=0, outro=0)
    assert len(slots) == 2
    assert all("card" not in s for s in slots)


@pytest.mark.parametrize("speech, intro, outro", CASES.values(), ids=CASES.keys())
def test_slots_overlap_by_exactly_the_crossfade(speech, intro, outro):
    slots = plan_timeline(speech, intro=intro, outro=outro)
    for prev, nxt in zip(slots, slots[1:]):
        assert nxt["start"] == pytest.approx(prev["start"] + prev["length"] - XFADE)


@pytest.mark.parametrize("speech, intro, outro", CASES.values(), ids=CASES.keys())
def test_only_narrated_slots_have_voice_at(speech, intro, outro):
    for slot in plan_timeline(speech, intro=intro, outro=outro):
        assert ("card" in slot) != ("voice_at" in slot)
