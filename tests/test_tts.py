import pytest

from vidgen.tts import _weight, estimate_words


@pytest.mark.parametrize("word, expected", [
    ("cat", 1),
    ("banana", 3),
    ("queue", 1),   # one vowel run
    ("rhythm", 1),  # y counts as a vowel
    ("nth", 1),     # no vowels: floor of one syllable
    ("hello,", 3.2),
    ("end.", 3.0),
    ("why?", 3.0),
])
def test_weight(word, expected):
    assert _weight(word) == pytest.approx(expected)


def test_estimate_empty_text():
    assert estimate_words("", 3.0) == []


def test_estimate_keeps_word_text_with_punctuation():
    text = "Hello, brave new world."
    assert [w.text for w in estimate_words(text, 4.0)] == text.split()


def test_estimate_starts_at_lead():
    assert estimate_words("one two", 3.0)[0].start == pytest.approx(0.05)
    assert estimate_words("one two", 3.0, lead=0.3)[0].start == pytest.approx(0.3)


def test_estimate_words_are_contiguous():
    ws = estimate_words("Hello, brave new world. Bye!", 5.0)
    for a, b in zip(ws, ws[1:]):
        assert a.end == pytest.approx(b.start)


def test_estimate_ends_a_tenth_before_duration():
    assert estimate_words("one two three", 3.0)[-1].end == pytest.approx(2.9)


def test_estimate_durations_are_proportional_to_weight():
    short, long = estimate_words("a banana.", 3.0)
    assert (long.end - long.start) / (short.end - short.start) == pytest.approx(5.0)


def test_estimate_very_short_duration_uses_span_floor():
    assert estimate_words("one two", 0.1)[-1].end == pytest.approx(0.15)
