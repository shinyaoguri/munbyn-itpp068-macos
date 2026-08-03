"""日本語の組版 (折り返し・禁則処理・描画) のテスト。"""

from __future__ import annotations

import pytest

from itpp068.fonts import load_font
from itpp068.text import NO_LINE_END, NO_LINE_START, TextStyle, render_text, wrap_text

#: 全角 1 文字がちょうど 24px になるので、576px = 全角 24 文字。
FONT_SIZE = 24
WIDTH = 576


@pytest.fixture
def font():  # type: ignore[no-untyped-def]
    return load_font(FONT_SIZE)


class TestWrapping:
    def test_short_text_stays_on_one_line(self, font) -> None:  # type: ignore[no-untyped-def]
        assert wrap_text("こんにちは", font, WIDTH) == ["こんにちは"]

    def test_every_line_fits_within_width(self, font) -> None:  # type: ignore[no-untyped-def]
        text = "あ" * 100
        for line in wrap_text(text, font, WIDTH):
            assert font.getlength(line) <= WIDTH

    def test_wraps_at_exact_capacity(self, font) -> None:  # type: ignore[no-untyped-def]
        # 全角 24 文字ちょうどは 1 行、25 文字なら 2 行になる。
        assert len(wrap_text("あ" * 24, font, WIDTH)) == 1
        assert len(wrap_text("あ" * 25, font, WIDTH)) == 2

    def test_explicit_newline_forces_a_break(self, font) -> None:  # type: ignore[no-untyped-def]
        assert wrap_text("あ\nい", font, WIDTH) == ["あ", "い"]

    def test_empty_string_yields_a_single_blank_line(self, font) -> None:  # type: ignore[no-untyped-def]
        assert wrap_text("", font, WIDTH) == [""]

    def test_newlines_only_yield_blank_lines(self, font) -> None:  # type: ignore[no-untyped-def]
        assert wrap_text("\n\n", font, WIDTH) == ["", "", ""]

    def test_latin_word_is_not_split_when_it_fits(self, font) -> None:  # type: ignore[no-untyped-def]
        lines = wrap_text("あ" * 22 + " responsibility", font, WIDTH)
        assert "responsibility" in lines[1]

    def test_url_is_kept_intact(self, font) -> None:  # type: ignore[no-untyped-def]
        url = "https://example.com/very/long/path?query=1"
        lines = wrap_text("あ" * 20 + url, font, WIDTH)
        assert any(url == line for line in lines)

    def test_oversized_token_is_hard_split(self, font) -> None:  # type: ignore[no-untyped-def]
        lines = wrap_text("A" * 200, font, WIDTH)
        assert len(lines) > 1
        assert "".join(lines) == "A" * 200
        for line in lines:
            assert font.getlength(line) <= WIDTH

    def test_leading_spaces_of_a_wrapped_line_are_dropped(self, font) -> None:  # type: ignore[no-untyped-def]
        for line in wrap_text("あ" * 24 + "   " + "い" * 5, font, WIDTH):
            assert not line.startswith(" ")

    def test_rejects_non_positive_width(self, font) -> None:  # type: ignore[no-untyped-def]
        with pytest.raises(ValueError, match="max_width"):
            wrap_text("あ", font, 0)


class TestKinsoku:
    def test_line_start_and_end_sets_are_disjoint(self) -> None:
        # 重なりがあると、ぶら下げと追い出しが往復して収束しなくなる。
        assert not (NO_LINE_START & NO_LINE_END)

    def test_punctuation_never_starts_a_line(self, font) -> None:  # type: ignore[no-untyped-def]
        # 24 文字目で改行した直後に句点が来る配置を作る。
        lines = wrap_text("あ" * 24 + "。" + "い" * 10, font, WIDTH)
        for line in lines[1:]:
            assert line[0] not in NO_LINE_START

    def test_closing_bracket_never_starts_a_line(self, font) -> None:  # type: ignore[no-untyped-def]
        lines = wrap_text("あ" * 23 + "（か）" + "い" * 10, font, WIDTH)
        for line in lines[1:]:
            assert line[0] not in NO_LINE_START

    def test_opening_bracket_never_ends_a_line(self, font) -> None:  # type: ignore[no-untyped-def]
        lines = wrap_text("あ" * 23 + "「かぎ括弧」" + "い" * 10, font, WIDTH)
        for line in lines[:-1]:
            assert line[-1] not in NO_LINE_END

    def test_kinsoku_preserves_all_characters(self, font) -> None:  # type: ignore[no-untyped-def]
        source = "あ" * 23 + "、。「テスト」（かっこ）" + "い" * 30
        assert "".join(wrap_text(source, font, WIDTH)) == source

    def test_hanging_punctuation_stays_within_paper_width(self, font) -> None:  # type: ignore[no-untyped-def]
        # ぶら下げで印字幅を超えるとラスタ化に失敗するため、必ず収まっていること。
        for line in wrap_text(("あ" * 24 + "。") * 5, font, WIDTH):
            assert font.getlength(line) <= WIDTH


class TestRendering:
    def test_output_width_matches_requested_width(self) -> None:
        assert render_text("あ", width=WIDTH).width == WIDTH

    def test_output_is_grayscale(self) -> None:
        assert render_text("あ", width=WIDTH).mode == "L"

    def test_height_grows_with_line_count(self) -> None:
        one = render_text("あ", width=WIDTH).height
        three = render_text("あ\nい\nう", width=WIDTH).height
        assert three == pytest.approx(one * 3, abs=2)

    def test_scale_enlarges_output(self) -> None:
        normal = render_text("あ", width=WIDTH, style=TextStyle(scale=1)).height
        doubled = render_text("あ", width=WIDTH, style=TextStyle(scale=2)).height
        assert doubled > normal

    def test_text_actually_draws_dark_pixels(self) -> None:
        darkest, _ = render_text("あいうえお", width=WIDTH).getextrema()
        assert darkest < 128

    def test_blank_text_draws_nothing(self) -> None:
        darkest, _ = render_text("", width=WIDTH).getextrema()
        assert darkest == 255

    def test_invert_produces_a_dark_background(self) -> None:
        image = render_text("あ", width=WIDTH, style=TextStyle(invert=True))
        assert image.getpixel((0, 0)) == 0

    def test_alignment_moves_content_horizontally(self) -> None:
        def leftmost_dark_column(align: str) -> int:
            image = render_text("あ", width=WIDTH, style=TextStyle(align=align))  # type: ignore[arg-type]
            for x in range(image.width):
                if any(image.getpixel((x, y)) < 128 for y in range(image.height)):
                    return x
            raise AssertionError("暗い画素が見つかりません")

        assert leftmost_dark_column("left") < leftmost_dark_column("center")
        assert leftmost_dark_column("center") < leftmost_dark_column("right")

    def test_underline_adds_dark_pixels(self) -> None:
        def dark_pixels(**style: object) -> int:
            image = render_text("あ", width=WIDTH, style=TextStyle(**style))  # type: ignore[arg-type]
            return sum(image.histogram()[:128])

        assert dark_pixels(underline=True) > dark_pixels()

    def test_rejects_non_positive_width(self) -> None:
        with pytest.raises(ValueError, match="width"):
            render_text("あ", width=0)


class TestTextStyleValidation:
    @pytest.mark.parametrize(
        ("kwargs", "message"),
        [
            ({"font_size": 0}, "font_size"),
            ({"scale": 0}, "scale"),
            ({"scale": 9}, "scale"),
            ({"line_spacing": 0}, "line_spacing"),
            ({"align": "middle"}, "align"),
        ],
    )
    def test_rejects_invalid_values(self, kwargs: dict[str, object], message: str) -> None:
        with pytest.raises(ValueError, match=message):
            TextStyle(**kwargs)  # type: ignore[arg-type]

    def test_pixel_size_is_font_size_times_scale(self) -> None:
        assert TextStyle(font_size=24, scale=3).pixel_size == 72
