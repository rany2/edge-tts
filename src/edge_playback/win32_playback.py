"""Functions to play audio on Windows using native win32 APIs"""

import sys
import time

from .util import pr_err


def play_mp3_win32(mp3_fname: str) -> None:
    """Play mp3 file with given path using win32 API"""

    if sys.platform != "win32":
        raise NotImplementedError("Function only available on Windows")

    # pylint: disable-next=import-outside-toplevel
    from ctypes import create_unicode_buffer, windll, wintypes  # type: ignore

    _get_short_path_name_w = windll.kernel32.GetShortPathNameW
    _get_short_path_name_w.argtypes = [
        wintypes.LPCWSTR,
        wintypes.LPWSTR,
        wintypes.DWORD,
    ]
    _get_short_path_name_w.restype = wintypes.DWORD

    def get_short_path_name(long_name: str) -> str:
        """
        Gets the DOS-safe short path name of a given long path.
        http://stackoverflow.com/a/23598461/200291
        """
        output_buf_size = 0
        while True:
            output_buf = create_unicode_buffer(output_buf_size)
            needed = _get_short_path_name_w(long_name, output_buf, output_buf_size)
            if needed == 0:
                return long_name
            if output_buf_size >= needed:
                return output_buf.value
            output_buf_size = needed

    mci_send_string_w = windll.winmm.mciSendStringW
    mci_send_string_w.argtypes = [
        wintypes.LPCWSTR,
        wintypes.LPWSTR,
        wintypes.UINT,
        wintypes.HANDLE,
    ]
    mci_send_string_w.restype = wintypes.DWORD

    def mci_send(msg: str) -> str:
        """Send MCI command string and return its reply"""
        reply = create_unicode_buffer(64)
        result = mci_send_string_w(msg, reply, len(reply), 0)
        if result != 0:
            pr_err(f"Error {result} in mciSendString {msg}. Exiting.")
            sys.exit(1)
        return reply.value

    mp3_shortname = get_short_path_name(mp3_fname)

    mci_send("Close All")
    mci_send(f'Open "{mp3_shortname}" Type MPEGVideo Alias theMP3')
    try:
        mci_send("Play theMP3")
        # Poll instead of "Play theMP3 Wait": Python can't handle Ctrl+C
        # until a blocking foreign call returns, i.e. until playback ends.
        # Right after Play, the mode can briefly be "seeking" or "not ready".
        while mci_send("Status theMP3 Mode") in ("playing", "seeking", "not ready"):
            time.sleep(0.1)
    finally:
        mci_send("Close theMP3")
