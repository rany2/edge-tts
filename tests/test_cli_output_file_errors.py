import asyncio
import tempfile

import pytest

from edge_tts.data_classes import UtilArgs
from edge_tts.util import _run_tts


def _make_args(**overrides: object) -> UtilArgs:
    args = UtilArgs()
    args.text = "hello"
    args.voice = "en-US-EmmaMultilingualNeural"
    args.rate = "+0%"
    args.volume = "+0%"
    args.pitch = "+0Hz"
    args.proxy = None
    args.write_media = None
    args.write_subtitles = None
    args.no_progress = True
    for key, value in overrides.items():
        setattr(args, key, value)
    return args


@pytest.mark.parametrize("field", ["write_media", "write_subtitles"])
def test_output_open_failure_preserves_original_error(field: str) -> None:
    bad_path = tempfile.gettempdir()

    with pytest.raises(OSError):
        asyncio.run(_run_tts(_make_args(**{field: bad_path})))
