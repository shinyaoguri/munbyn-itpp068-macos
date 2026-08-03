"""フォント解決のテスト。"""

from __future__ import annotations

from pathlib import Path

import pytest

from itpp068 import fonts
from itpp068.errors import FontNotFoundError


@pytest.fixture(autouse=True)
def clear_caches() -> None:
    """候補や環境変数を差し替えるテストのため、キャッシュを毎回捨てる。"""
    fonts.resolve_font.cache_clear()
    fonts.load_font.cache_clear()


class TestResolveFont:
    def test_finds_a_font_on_this_machine(self) -> None:
        assert fonts.resolve_font().path.is_file()

    def test_bold_resolves_to_a_font_as_well(self) -> None:
        assert fonts.resolve_font(bold=True).path.is_file()

    def test_environment_variable_overrides_candidates(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        existing = fonts.resolve_font().path
        monkeypatch.setenv("ITPP068_FONT", str(existing))
        fonts.resolve_font.cache_clear()
        assert fonts.resolve_font().path == existing

    def test_environment_variable_can_specify_a_ttc_face_index(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        existing = fonts.resolve_font().path
        monkeypatch.setenv("ITPP068_FONT", f"{existing}:2")
        fonts.resolve_font.cache_clear()
        spec = fonts.resolve_font()
        assert spec.path == existing
        assert spec.index == 2

    def test_missing_override_reports_the_path(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("ITPP068_FONT", "/nonexistent/font.ttf")
        fonts.resolve_font.cache_clear()
        with pytest.raises(FontNotFoundError, match=r"/nonexistent/font\.ttf"):
            fonts.resolve_font()

    def test_reports_a_useful_message_when_nothing_is_available(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("ITPP068_FONT", raising=False)
        monkeypatch.setattr(fonts, "REGULAR_CANDIDATES", ())
        monkeypatch.setattr(fonts, "BOLD_CANDIDATES", ())
        monkeypatch.setattr(fonts, "_from_fontconfig", lambda: None)
        fonts.resolve_font.cache_clear()
        with pytest.raises(FontNotFoundError, match="ITPP068_FONT"):
            fonts.resolve_font()

    def test_falls_back_to_fontconfig(self, monkeypatch: pytest.MonkeyPatch) -> None:
        discovered = fonts.FontSpec(fonts.resolve_font().path)
        monkeypatch.delenv("ITPP068_FONT", raising=False)
        monkeypatch.setattr(fonts, "REGULAR_CANDIDATES", ())
        monkeypatch.setattr(fonts, "BOLD_CANDIDATES", ())
        monkeypatch.setattr(fonts, "_from_fontconfig", lambda: discovered)
        fonts.resolve_font.cache_clear()
        assert fonts.resolve_font() == discovered

    def test_bold_falls_back_to_regular_when_no_bold_face_exists(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        regular = fonts.resolve_font()
        monkeypatch.setattr(fonts, "BOLD_CANDIDATES", ())
        fonts.resolve_font.cache_clear()
        assert fonts.resolve_font(bold=True) == regular


class TestLoadFont:
    def test_loads_at_the_requested_size(self) -> None:
        # 全角 1 文字の送り幅は字面サイズと一致するのが日本語フォントの慣習。
        assert fonts.load_font(24).getlength("あ") == pytest.approx(24, abs=2)

    def test_scales_with_size(self) -> None:
        assert fonts.load_font(48).getlength("あ") > fonts.load_font(24).getlength("あ")

    def test_results_are_cached(self) -> None:
        assert fonts.load_font(24) is fonts.load_font(24)

    def test_rejects_non_positive_size(self) -> None:
        with pytest.raises(ValueError, match="size"):
            fonts.load_font(0)

    def test_reports_unreadable_font_file(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        broken = tmp_path / "broken.ttf"
        broken.write_bytes(b"not a font")
        monkeypatch.setattr(fonts, "resolve_font", lambda **kwargs: fonts.FontSpec(broken))
        fonts.load_font.cache_clear()
        with pytest.raises(FontNotFoundError, match="読み込めません"):
            fonts.load_font(24)


def test_available_fonts_returns_existing_files_only() -> None:
    found = fonts.available_fonts()
    assert found, "このマシンで日本語フォントが 1 つも見つかりません"
    assert all(spec.path.is_file() for spec in found)
