import logging

import pytest

from vidgen.util import log, redact


@pytest.mark.parametrize("text, expected", [
    ("429 for url: https://pixabay.com/api/?key=SECRET&q=sea", "429 for url: https://pixabay.com/api/?key=***&q=sea"),
    ("with url: /api/videos/?q=sea&key=SECRET (Caused by", "with url: /api/videos/?q=sea&key=*** (Caused by"),
    ("cut off mid-key: /api/?key=SEC", "cut off mid-key: /api/?key=***"),
    ("/x?api_key=SECRET&access_token=SECRET", "/x?api_key=***&access_token=***"),
    ("https://api.example/?q=monkey&keyword=sea", "https://api.example/?q=monkey&keyword=sea"),
    ("no url here, 100% fine", "no url here, 100% fine"),
])
def test_redact_hides_credentials_and_nothing_else(text, expected):
    assert redact(text) == expected


def test_every_vidgen_log_message_is_redacted(caplog):
    with caplog.at_level(logging.DEBUG, logger="vidgen"):
        log.warning("failed %d%%: %s", 50, ValueError("https://pixabay.com/api/?key=SECRET&q=sea"))
    assert caplog.messages == ["failed 50%: https://pixabay.com/api/?key=***&q=sea"]
