import re

import pytest

from vidgen.captions import _esc, _srt_ts, _ts, build, chunk
from vidgen.tts import Word

HIGHLIGHT = r"{\c&H0000E5FF&}"


def words(*texts):
    return [Word(t, i * 0.5, i * 0.5 + 0.4) for i, t in enumerate(texts)]


def texts(groups):
    return [[w.text for w in g] for g in groups]


@pytest.mark.parametrize("t, expected", [
    (0, "0:00:00.00"),
    (3661.5, "1:01:01.50"),
    (-1, "0:00:00.00"),
    (59.994, "0:00:59.99"),
    (59.996, "0:01:00.00"),
    (3599.996, "1:00:00.00"),
])
def test_ts(t, expected):
    assert _ts(t) == expected


@pytest.mark.parametrize("t, expected", [
    (0, "00:00:00,000"),
    (3723.4567, "01:02:03,457"),
    (59.9996, "00:01:00,000"),
    (-5, "00:00:00,000"),
])
def test_srt_ts(t, expected):
    assert _srt_ts(t) == expected


def test_esc_strips_backslash_and_swaps_braces():
    assert _esc("a{b}\\c") == "a(b)c"


def test_chunk_empty():
    assert chunk([]) == []


def test_chunk_at_most_three_words():
    assert texts(chunk(words("a", "b", "c", "d", "e"))) == [["a", "b", "c"], ["d", "e"]]


def test_chunk_splits_when_text_would_exceed_18_chars():
    # "alpha beta gamma" is 16 chars; adding "delta" would make 22.
    assert texts(chunk(words("alpha", "beta", "gam", "delta"))) == [["alpha", "beta", "gam"], ["delta"]]
    assert texts(chunk(words("abcdefgh", "ijklmnopq", "r"))) == [["abcdefgh", "ijklmnopq"], ["r"]]
    assert texts(chunk(words("abcdefgh", "ijklmnopqr", "s"))) == [["abcdefgh"], ["ijklmnopqr", "s"]]


@pytest.mark.parametrize("mark", list(".,!?;:"))
def test_chunk_ends_group_after_punctuation(mark):
    assert texts(chunk(words("hi" + mark, "there"))) == [["hi" + mark], ["there"]]


def test_chunk_long_word_is_its_own_group():
    long = "x" * 25
    assert texts(chunk(words("a", long, "b"))) == [["a"], [long], ["b"]]


def test_chunk_leading_long_word_stands_alone():
    long = "x" * 25
    assert texts(chunk(words(long, "b"))) == [[long], ["b"]]


SCENES = [
    {"start": 0.0, "duration": 4.0, "headline": "Big {deal}",
     "words": [Word("Hello", 0.1, 0.4), Word("brave", 0.5, 0.9), Word("world.", 1.0, 1.5), Word("Bye", 2.0, 2.4)]},
    {"start": 5.0, "duration": 3.0, "headline": "",
     "words": [Word("Second", 0.2, 0.6), Word("scene", 0.7, 1.1)]},
]


def run_build(tmp_path, scenes=SCENES, width=1080, height=1920):
    ass, srt = tmp_path / "c.ass", tmp_path / "c.srt"
    build(scenes, width, height, ass, srt)
    return ass.read_text(encoding="utf-8"), srt.read_text(encoding="utf-8")


def test_build_srt_numbers_cues_across_scenes_and_offsets_times(tmp_path):
    _, srt = run_build(tmp_path)
    cues = [c.split("\n") for c in srt.strip().split("\n\n")]
    assert [c[0] for c in cues] == ["1", "2", "3"]
    assert [c[2] for c in cues] == ["Hello brave world.", "Bye", "Second scene"]
    assert cues[0][1] == "00:00:00,100 --> 00:00:01,500"
    assert cues[1][1] == "00:00:02,000 --> 00:00:02,400"
    assert cues[2][1] == "00:00:05,200 --> 00:00:06,100"


def test_build_ass_vertical_resolution_and_event_counts(tmp_path):
    ass, _ = run_build(tmp_path)
    assert "PlayResX: 1080" in ass and "PlayResY: 1920" in ass
    caption_lines = [l for l in ass.splitlines() if l.startswith("Dialogue: 0,")]
    assert len(caption_lines) == sum(len(s["words"]) for s in SCENES)
    assert all(l.count(HIGHLIGHT) == 1 for l in caption_lines)


def test_build_ass_headline_is_uppercased_escaped_and_delayed(tmp_path):
    ass, _ = run_build(tmp_path)
    headlines = [l for l in ass.splitlines() if l.startswith("Dialogue: 1,")]
    assert len(headlines) == 1
    assert headlines[0].startswith(f"Dialogue: 1,{_ts(0.0 + 0.15)},")
    assert headlines[0].endswith("BIG (DEAL)")


def test_build_ass_headline_at_overrides_scene_start(tmp_path):
    scene = dict(SCENES[0], start=2.0, headline_at=3.5)
    ass, _ = run_build(tmp_path, [scene])
    (line,) = [l for l in ass.splitlines() if l.startswith("Dialogue: 1,")]
    assert line.startswith(f"Dialogue: 1,{_ts(3.5 + 0.15)},")


@pytest.mark.parametrize("width, height, expected", [
    (1080, 1920, int(1080 * 0.085)),
    (1920, 1080, int(1920 * 0.055)),
])
def test_build_caption_font_size_by_orientation(tmp_path, width, height, expected):
    ass, _ = run_build(tmp_path, width=width, height=height)
    assert f"PlayResX: {width}" in ass and f"PlayResY: {height}" in ass
    size = re.search(r"^Style: Caption,[^,]*,(\d+),", ass, re.M).group(1)
    assert int(size) == expected
