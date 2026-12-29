"""Text preprocessing: cleaning input and splitting it into request-sized chunks."""

import re
from collections.abc import Generator
from typing import Union

# Keep tab (9), LF (10) and CR (13), which are allowed by XML.
_INCOMPATIBLE_CHARACTERS = dict.fromkeys((*range(9), 11, 12, *range(14, 32)), " ")


def remove_incompatible_characters(string: Union[str, bytes]) -> str:
    """
    The service does not support a couple character ranges.
    Most important being the vertical tab character which is
    commonly present in OCR-ed PDFs. Not doing this will
    result in an error from the service.

    Args:
        string (str or bytes): The string to be cleaned.

    Returns:
        str: The cleaned string.
    """
    if isinstance(string, bytes):
        string = string.decode("utf-8")
    if not isinstance(string, str):
        raise TypeError("string must be str or bytes")

    return string.translate(_INCOMPATIBLE_CHARACTERS)


def _find_last_newline_or_space_within_limit(text: bytes, limit: int) -> int:
    """
    Finds the index of the rightmost preferred split character (newline or space)
    within the initial `limit` bytes of the text.

    This helps find a natural word or sentence boundary for splitting, prioritizing
    newlines over spaces.

    Args:
        text (bytes): The byte string to search within.
        limit (int): The maximum index (exclusive) to search up to.

    Returns:
        int: The index of the last found newline or space within the limit,
             or -1 if neither is found in that range.
    """
    # Prioritize finding a newline character
    split_at = text.rfind(b"\n", 0, limit)
    # If no newline is found, search for a space
    if split_at < 0:
        split_at = text.rfind(b" ", 0, limit)
    return split_at


# Chinese and Japanese don't put spaces between words, so long text may only be
# splittable after punctuation. Ends of sentences are preferred over pauses
# inside them; closing quotes and brackets stay with the text they close.
_CJK_SPLIT_PATTERNS = tuple(
    re.compile(f"(?:{marks})(?:」|』|”|’|）|】|》)*".encode())
    for marks in ("。|！|？|…", "，|、|；|：")
)


def _find_last_cjk_punctuation(text: bytes) -> int:
    """
    Finds the index just after the last CJK punctuation mark in the text.

    Args:
        text (bytes): The UTF-8 encoded text to search within.

    Returns:
        int: The index after the last end of a sentence, else after the last
             pause inside a sentence, or -1 if there is neither.
    """
    for pattern in _CJK_SPLIT_PATTERNS:
        ends = [match.end() for match in pattern.finditer(text)]
        if ends:
            return ends[-1]
    return -1


# Every chunk is a separate request, so a split inside a sentence is heard as a
# pause and cuts its subtitle in two. The best places to split come first: blank
# lines, newlines (they may only wrap a line), then ends of sentences. A mark that
# needs a space after it ("3.5") only ends a sentence if no lowercase letter
# follows ("e.g. this").
_NATURAL_BREAK_PATTERNS = tuple(
    re.compile(pattern.encode())
    for pattern in (
        r"\n[ \t\r]*\n",
        r"\n",
        r"(?:[.!?]|…|؟|۔|।)(?:[\"')\]]|”|’|»)*(?=\s+[^\sa-z])"
        r"|(?:。|！|？)(?:」|』|”|’|）|】|》)*",
    )
)


def _find_last_natural_break(text: bytes) -> int:
    """
    Finds the index just after the last natural break in the second half of the
    text. Ignoring the first half keeps the number of requests down.

    Args:
        text (bytes): The UTF-8 encoded text to search within.

    Returns:
        int: The index after the last break of the best kind found, or -1 if
             there is none.
    """
    for pattern in _NATURAL_BREAK_PATTERNS:
        ends = [match.end() for match in pattern.finditer(text, len(text) // 2)]
        if ends:
            return ends[-1]
    return -1


def _find_safe_utf8_split_point(text_segment: bytes) -> int:
    """
    Finds the rightmost possible byte index such that the
    segment `text_segment[:index]` is a valid UTF-8 sequence.

    This prevents splitting in the middle of a multi-byte UTF-8 character.

    Args:
        text_segment (bytes): The byte segment being considered for splitting.

    Returns:
        int: The index of the safe split point. Returns 0 if no valid split
             point is found (e.g., if the first byte is part of a multi-byte
             sequence longer than the limit allows).
    """
    split_at = len(text_segment)
    while split_at > 0:
        try:
            text_segment[:split_at].decode("utf-8")
            # Found the largest valid UTF-8 sequence
            return split_at
        except UnicodeDecodeError:
            # The byte at split_at-1 is part of an incomplete multi-byte char, try earlier
            split_at -= 1

    return split_at


def _adjust_split_point_for_xml_entity(text: bytes, split_at: int) -> int:
    """
    Adjusts a proposed split point backward to prevent splitting inside an XML entity.

    For example, if `text` is `b"this &amp; that"` and `split_at` falls between
    `&` and `;`, this function moves `split_at` to the index before `&`.

    Args:
        text (bytes): The text segment being considered.
        split_at (int): The proposed split point index, determined by whitespace
                        or UTF-8 safety.

    Returns:
        int: The adjusted split point index. It will be moved to the '&'
             if an unterminated entity is detected right before the original `split_at`.
             Otherwise, the original `split_at` is returned.
    """
    while split_at > 0 and b"&" in text[:split_at]:
        ampersand_index = text.rindex(b"&", 0, split_at)
        # Check if a semicolon exists between the ampersand and the split point
        if text.find(b";", ampersand_index, split_at) != -1:
            # Found a terminated entity (like &amp;), safe to break at original split_at
            break

        # Ampersand is not terminated before split_at, move split_at to it
        split_at = ampersand_index

    return split_at


def split_text_by_byte_length(
    text: Union[str, bytes], byte_length: int
) -> Generator[bytes, None, None]:
    """
    Splits text into chunks, each not exceeding a maximum byte length.

    This function prioritizes splitting at natural boundaries (blank lines,
    newlines, ends of sentences, spaces, then CJK punctuation) while ensuring that:
    1. No chunk exceeds `byte_length` bytes.
    2. Chunks do not end with an incomplete UTF-8 multi-byte character.
    3. Chunks do not split XML entities (like `&amp;`) in the middle.

    Args:
        text (str or bytes): The input text. If str, it's encoded to UTF-8.
        byte_length (int): The maximum allowed byte length for any yielded chunk.
                           Must be positive.

    Yields:
        bytes: Text chunks (UTF-8 encoded, stripped of leading/trailing whitespace)
               that conform to the byte length and integrity constraints.

    Raises:
        TypeError: If `text` is not str or bytes.
        ValueError: If `byte_length` is not positive, or if a split point
                    cannot be determined (e.g., due to extremely small byte_length
                    relative to character/entity sizes).
    """
    if isinstance(text, str):
        text = text.encode("utf-8")
    if not isinstance(text, bytes):
        raise TypeError("text must be str or bytes")

    if byte_length <= 0:
        raise ValueError("byte_length must be greater than 0")

    # Slice only the current window. Copying the entire remaining text for
    # each chunk makes splitting long documents quadratic.
    start = 0
    while len(text) - start > byte_length:
        window = text[start : start + byte_length]
        # Find the initial split point based on natural breaks, whitespace or
        # UTF-8 boundary
        split_at = _find_last_natural_break(window)

        if split_at < 0:
            split_at = _find_last_newline_or_space_within_limit(window, byte_length)

        if split_at < 0:
            split_at = _find_last_cjk_punctuation(window)

        if split_at < 0:
            ## Nothing better was found, so we need to find a safe UTF-8 split point
            split_at = _find_safe_utf8_split_point(window)

        # Adjust the split point to avoid cutting in the middle of an xml entity, such as '&amp;'
        split_at = _adjust_split_point_for_xml_entity(window, split_at)

        if split_at < 0 or (split_at == 0 and not window[:1].isspace()):
            # This should not happen if byte_length is reasonable,
            # but guards against edge cases. Skipping a byte here would
            # silently drop part of a character or entity.
            raise ValueError(
                "Maximum byte length is too small or "
                "invalid text structure near '&' or invalid UTF-8"
            )

        # Yield the chunk
        chunk = window[:split_at].strip()
        if chunk:
            yield chunk

        # If split_at is 0, the window starts with whitespace that strip() would
        # remove anyway, so advance by 1 to avoid an infinite loop
        start += max(1, split_at)

    # Yield the remaining part
    remaining_chunk = text[start:].strip()
    if remaining_chunk:
        yield remaining_chunk
