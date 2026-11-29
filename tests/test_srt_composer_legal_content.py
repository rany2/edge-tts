from datetime import timedelta

from edge_tts.srt_composer import Subtitle, compose, make_legal_content


def test_make_legal_content_strips_trailing_newline():
    assert make_legal_content("foo\n") == "foo"


def test_compose_does_not_emit_extra_blank_line():
    subtitle = Subtitle(1, timedelta(0), timedelta(seconds=1), "foo\n")
    assert compose([subtitle]) == "1\n00:00:00,000 --> 00:00:01,000\nfoo\n\n"
