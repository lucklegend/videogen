import pytest
from PIL import Image, ImageChops, ImageFilter

from vidgen.thumbnails import LINE_HEIGHT, PLATFORMS, draw_thumbnail, fit, sharpness, write_thumbnails

HOOKS = ["WHY?", "10,000 Identical Resumes", "Incomprehensibilities Everywhere Now", "a b c d e f"]


@pytest.mark.parametrize("platform", PLATFORMS, ids=lambda p: p.name)
@pytest.mark.parametrize("text", HOOKS)
def test_text_stays_inside_the_safe_box(platform, text):
    bg = Image.new("RGB", (640, 360), (90, 90, 90))
    with_text = draw_thumbnail(bg, text, "", platform)
    assert with_text.size == platform.size
    # same picture with a blank word: the difference is exactly the drawn text
    box = ImageChops.difference(with_text, draw_thumbnail(bg, " ", "", platform)).getbbox()
    w, h = platform.size
    left, top, right, bottom = platform.box
    slack = 0.02 * max(w, h)  # the outline
    assert box[0] >= left * w - slack and box[1] >= top * h - slack
    assert box[2] <= right * w + slack and box[3] <= bottom * h + slack


def test_fit_keeps_every_word_in_order():
    words = "ONE TWO THREE FOUR".split()
    font, lines = fit(words, 400, 300, 200)
    assert sum(lines, []) == words
    assert len(lines) * font.size * LINE_HEIGHT <= 300


def test_accent_matches_despite_case_and_punctuation():
    bg = Image.new("RGB", (640, 360))
    plain = draw_thumbnail(bg, "Zero left?", "", PLATFORMS[0])
    assert ImageChops.difference(plain, draw_thumbnail(bg, "Zero left?", "LEFT", PLATFORMS[0])).getbbox()


def test_sharp_frame_scores_higher_than_blurred():
    sharp = Image.effect_noise((960, 540), 80).convert("RGB")
    assert sharpness(sharp) > sharpness(sharp.filter(ImageFilter.GaussianBlur(8)))


def test_write_thumbnails_files_and_stale_options(tmp_path):
    src = tmp_path / "a.png"
    Image.new("RGB", (640, 360), (10, 90, 160)).save(src)
    hook = {"text": "Море", "accent": "", "title": "Заголовок", "scene": 1}
    out = tmp_path / "thumbnails"
    write_thumbnails([hook, hook], [src], out, tmp_path)
    write_thumbnails([hook], [src], out, tmp_path)
    assert sorted(p.name for p in out.iterdir()) == [
        "facebook-reels-1.jpg", "hooks.txt", "youtube-1.jpg", "youtube-shorts-1.jpg"]
    assert "Заголовок" in (out / "hooks.txt").read_text(encoding="utf-8")
