from vidgen.pipeline import write_credits


def test_credits_keep_non_latin_names(tmp_path):
    out = tmp_path / "credits.txt"
    write_credits(out, ["Photo by Иван Петров", "写真: 山田太郎"], "track.mp3")
    assert out.read_text(encoding="utf-8") == (
        "Scene 1: Photo by Иван Петров\nScene 2: 写真: 山田太郎\nMusic: track.mp3\n")
