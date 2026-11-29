"""Tests for edge_tts.drm."""

import re
from unittest import mock

import aiohttp
import pytest

from edge_tts.drm import DRM, generate_sec_ms_gec_v2
from edge_tts.exceptions import SkewAdjustmentError

TOKEN_RE = re.compile(r"^[0-9A-F]{16}-[0-9A-F]{64}$")


class TestSecMsGec:
    def test_format(self) -> None:
        assert TOKEN_RE.match(generate_sec_ms_gec_v2(1_700_000_000))

    def test_deterministic_within_five_minute_window(self) -> None:
        base = 1_700_000_100  # a multiple of 300
        assert generate_sec_ms_gec_v2(base) == generate_sec_ms_gec_v2(base + 299)
        assert generate_sec_ms_gec_v2(base) != generate_sec_ms_gec_v2(base + 300)

    def test_uses_clock_skew(self) -> None:
        with mock.patch.object(DRM, "get_unix_timestamp", return_value=1_700_000_100):
            assert DRM.generate_sec_ms_gec() == generate_sec_ms_gec_v2(1_700_000_100)


class TestClockSkew:
    def test_adjust_accumulates(self) -> None:
        DRM.adj_clock_skew_seconds(5)
        DRM.adj_clock_skew_seconds(-2)
        assert DRM.clock_skew_seconds == 3

    @pytest.mark.parametrize(
        "date, expected",
        [
            ("Tue, 14 Nov 2023 22:13:20 GMT", 1_700_000_000.0),
            ("not a date", None),
            ("", None),
        ],
    )
    def test_parse_rfc2616_date(self, date: str, expected: object) -> None:
        assert DRM.parse_rfc2616_date(date) == expected

    def _error(self, headers: object) -> aiohttp.ClientResponseError:
        return aiohttp.ClientResponseError(
            mock.Mock(),
            (),
            status=403,
            headers=headers,  # type: ignore[arg-type]
        )

    def test_handle_error_adjusts_skew_to_server_date(self) -> None:
        err = self._error({"Date": "Tue, 14 Nov 2023 22:13:20 GMT"})
        with mock.patch.object(DRM, "get_unix_timestamp", return_value=1_699_999_900):
            DRM.handle_client_response_error(err)
        assert DRM.clock_skew_seconds == 100

    @pytest.mark.parametrize("headers", [None, {}, {"Date": "garbage"}])
    def test_handle_error_without_usable_date_raises(self, headers: object) -> None:
        with pytest.raises(SkewAdjustmentError):
            DRM.handle_client_response_error(self._error(headers))


class TestMuid:
    def test_generate_muid(self) -> None:
        assert re.fullmatch(r"[0-9A-F]{32}", DRM.generate_muid())

    def test_headers_with_muid_does_not_mutate_input(self) -> None:
        headers = {"User-Agent": "x"}
        combined = DRM.headers_with_muid(headers)
        assert headers == {"User-Agent": "x"}
        assert re.fullmatch(r"muid=[0-9A-F]{32};", combined["Cookie"])
