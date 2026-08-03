"""PDF の描画とページ指定のテスト。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from conftest import make_pdf, make_pdf_with_image
from itpp068 import pdf
from itpp068.pdf import PdfError

pytest.importorskip("pypdfium2", reason="PDF の印字には pypdfium2 が必要")

WIDTH = 576


class TestPageCount:
    @pytest.mark.parametrize("pages", [1, 2, 5])
    def test_counts_pages(self, pages: int) -> None:
        assert pdf.page_count(make_pdf(pages)) == pages

    def test_accepts_a_path(self, pdf_path: Path) -> None:
        assert pdf.page_count(pdf_path) == 1

    def test_missing_file_is_reported(self) -> None:
        with pytest.raises(PdfError, match="見つかりません"):
            pdf.page_count("/nonexistent/report.pdf")

    def test_invalid_pdf_is_reported(self, tmp_path: Path) -> None:
        broken = tmp_path / "broken.pdf"
        broken.write_bytes("%PDF-1.4\nこれは PDF ではありません".encode())
        with pytest.raises(PdfError, match="開けません"):
            pdf.page_count(broken)


class TestParsePages:
    @pytest.mark.parametrize(
        ("spec", "expected"),
        [
            ("1", [1]),
            ("2,4", [2, 4]),
            ("1-3", [1, 2, 3]),
            ("1-2,5", [1, 2, 5]),
            (" 1 - 3 , 5 ", [1, 2, 3, 5]),
            ("3-3", [3]),
            ("2,2", [2, 2]),  # 同じページを 2 回刷る指定は有効
        ],
    )
    def test_parses_specs(self, spec: str, expected: list[int]) -> None:
        assert pdf.parse_pages(spec, total=10) == expected

    def test_accepts_the_last_page(self) -> None:
        assert pdf.parse_pages("10", total=10) == [10]

    @pytest.mark.parametrize("spec", ["0", "11", "9-12"])
    def test_rejects_pages_outside_the_document(self, spec: str) -> None:
        with pytest.raises(PdfError, match="存在しないページ"):
            pdf.parse_pages(spec, total=10)

    def test_rejects_a_reversed_range(self) -> None:
        with pytest.raises(PdfError, match="開始が終了より後"):
            pdf.parse_pages("5-2", total=10)

    @pytest.mark.parametrize("spec", ["abc", "1-", "-3", "1..3"])
    def test_rejects_malformed_specs(self, spec: str) -> None:
        with pytest.raises(PdfError, match="解釈できません"):
            pdf.parse_pages(spec, total=10)

    @pytest.mark.parametrize("spec", ["", " ", ",,"])
    def test_rejects_an_empty_spec(self, spec: str) -> None:
        with pytest.raises(PdfError, match="空"):
            pdf.parse_pages(spec, total=10)


class TestFittedEdge:
    """拡大率の基準にする辺の選び方。

    ここを間違えると、横長ページを 90 度回したときに必要より小さく描画してから
    拡大することになり、出力の寸法は正しいまま輪郭だけがぼやける。
    """

    @pytest.mark.parametrize("rotation", [0, 180])
    def test_upright_fits_the_width(self, rotation: int) -> None:
        assert pdf.fitted_edge(200, 300, rotation) == 200

    @pytest.mark.parametrize("rotation", [90, 270])
    def test_quarter_turn_fits_the_height(self, rotation: int) -> None:
        assert pdf.fitted_edge(200, 300, rotation) == 300

    def test_landscape_turned_upright_uses_the_short_edge(self) -> None:
        # 横長 (300x200) を 90 度回すと縦長になり、幅に来るのは元の高さ 200。
        assert pdf.fitted_edge(300, 200, 90) == 200

    def test_square_pages_are_unaffected_by_rotation(self) -> None:
        assert {pdf.fitted_edge(200, 200, r) for r in (0, 90, 180, 270)} == {200}


class TestRenderPages:
    def test_renders_every_page_at_the_requested_width(self) -> None:
        rendered = list(pdf.render_pages(make_pdf(3), width=WIDTH))
        assert len(rendered) == 3
        assert all(page.width == WIDTH for page in rendered)
        assert all(page.mode == "L" for page in rendered)

    def test_keeps_the_aspect_ratio(self) -> None:
        # 200x300pt のページなので、576 幅なら高さは 864 前後になる。
        page = next(iter(pdf.render_pages(make_pdf(1, 200, 300), width=WIDTH)))
        assert page.height == pytest.approx(WIDTH * 300 / 200, rel=0.01)

    def test_renders_ink(self) -> None:
        page = next(iter(pdf.render_pages(make_pdf(1), width=WIDTH)))
        assert sum(page.histogram()[:128]) > 0, "描画結果が真っ白です"

    def test_selects_the_requested_pages(self) -> None:
        rendered = list(pdf.render_pages(make_pdf(4), width=WIDTH, pages=[2, 4]))
        assert len(rendered) == 2

    def test_page_order_is_preserved(self) -> None:
        def ink_start(image: object) -> int:
            columns = [
                x
                for x in range(image.width)  # type: ignore[attr-defined]
                if any(
                    image.getpixel((x, y)) < 128  # type: ignore[attr-defined]
                    for y in range(image.height)  # type: ignore[attr-defined]
                )
            ]
            return min(columns)

        # 最小 PDF はページごとに矩形を右へずらしてあるので、順序を位置で判別できる。
        forward = [ink_start(p) for p in pdf.render_pages(make_pdf(3), width=WIDTH)]
        assert forward == sorted(forward)
        reverse = [
            ink_start(p) for p in pdf.render_pages(make_pdf(3), width=WIDTH, pages=[3, 1])
        ]
        assert reverse[0] > reverse[1]

    def test_rejects_pages_outside_the_document(self) -> None:
        with pytest.raises(PdfError, match="存在しないページ"):
            list(pdf.render_pages(make_pdf(2), width=WIDTH, pages=[5]))

    @pytest.mark.parametrize("rotation", [0, 90, 180, 270])
    def test_supported_rotations(self, rotation: int) -> None:
        page = next(
            iter(pdf.render_pages(make_pdf(1), width=WIDTH, rotation=rotation))
        )
        assert page.width == WIDTH

    def test_rotation_swaps_the_fitted_edge(self) -> None:
        # 縦長 (200x300) を 90 度回すと横長になり、同じ幅なら高さが縮む。
        upright = next(iter(pdf.render_pages(make_pdf(1, 200, 300), width=WIDTH)))
        turned = next(
            iter(pdf.render_pages(make_pdf(1, 200, 300), width=WIDTH, rotation=90))
        )
        assert turned.height < upright.height

    def test_rejects_an_unsupported_rotation(self) -> None:
        with pytest.raises(PdfError, match="rotation"):
            list(pdf.render_pages(make_pdf(1), rotation=45))

    @pytest.mark.parametrize("supersample", [0, -1])
    def test_rejects_an_invalid_supersample(self, supersample: int) -> None:
        with pytest.raises(PdfError, match="supersample"):
            list(pdf.render_pages(make_pdf(1), supersample=supersample))

    def test_rejects_a_non_positive_width(self) -> None:
        with pytest.raises(PdfError, match="width"):
            list(pdf.render_pages(make_pdf(1), width=0))

    def test_supersampling_does_not_change_the_output_size(self) -> None:
        sizes = {
            next(iter(pdf.render_pages(make_pdf(1), width=WIDTH, supersample=ss))).size
            for ss in (1, 2, 3)
        }
        assert len(sizes) == 1


class TestPhotoBoxes:
    """埋め込み画像の位置は PDFium が持つ実際の値から取る。

    文字と写真で二値化を変えるための情報なので、位置がずれると
    本文にディザがかかったり写真が潰れたりする。
    """

    def test_reports_embedded_images(self) -> None:
        page = next(iter(pdf.render(make_pdf_with_image(), width=WIDTH)))
        assert len(page.photo_boxes) == 1

    def test_box_matches_the_declared_position(self) -> None:
        # ページ 200x300pt に (20,180)-(120,260) で配置。576 幅なので倍率 2.88。
        # PDF は左下原点なので上下が入れ替わる。
        page = next(
            iter(pdf.render(make_pdf_with_image(width=200, height=300), width=WIDTH))
        )
        left, top, right, bottom = page.photo_boxes[0]
        assert left == pytest.approx(20 * 2.88, abs=2)
        assert right == pytest.approx(120 * 2.88, abs=2)
        assert top == pytest.approx((300 - 260) * 2.88, abs=2)
        assert bottom == pytest.approx((300 - 180) * 2.88, abs=2)

    def test_box_actually_contains_the_gradient(self) -> None:
        page = next(iter(pdf.render(make_pdf_with_image(), width=WIDTH)))
        inside = page.image.crop(page.photo_boxes[0])
        # 埋め込んだのは階調画像なので、中間調が多数あるはず。
        assert len({value for value in inside.histogram() if value}) > 5
        assert sum(inside.histogram()[40:216]) > 0

    def test_pages_without_images_report_none(self) -> None:
        page = next(iter(pdf.render(make_pdf(1), width=WIDTH)))
        assert page.photo_boxes == ()

    def test_rotation_reports_no_boxes(self) -> None:
        # 回転後の座標対応を保証できないため、位置は返さない。
        page = next(
            iter(pdf.render(make_pdf_with_image(), width=WIDTH, rotation=90))
        )
        assert page.photo_boxes == ()

    def test_page_numbers_are_reported(self) -> None:
        pages = list(pdf.render(make_pdf(3), width=WIDTH, pages=[3, 1]))
        assert [page.number for page in pages] == [3, 1]

    def test_render_pages_still_yields_plain_images(self) -> None:
        # 以前からある API の戻り値は変えない。
        images = list(pdf.render_pages(make_pdf(2), width=WIDTH))
        assert all(image.mode == "L" for image in images)
        assert all(image.width == WIDTH for image in images)


class TestResourceCleanup:
    """開いた PDF を閉じないと、pypdfium2 が終了時に警告を出す。"""

    @staticmethod
    def _spy(monkeypatch: pytest.MonkeyPatch) -> list[str]:
        closed: list[str] = []
        original_open = pdf._open

        def wrapped(source: object, password: object) -> object:
            document = original_open(source, password)  # type: ignore[arg-type]

            class Watched:
                def __len__(self) -> int:
                    return len(document)

                def __getitem__(self, index: int) -> object:
                    page = document[index]
                    original_close = page.close

                    def close() -> None:
                        closed.append("page")
                        original_close()

                    page.close = close  # type: ignore[method-assign]
                    return page

                def close(self) -> None:
                    closed.append("document")
                    document.close()

            return Watched()

        monkeypatch.setattr(pdf, "_open", wrapped)
        return closed

    def test_page_count_closes_the_document(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        closed = self._spy(monkeypatch)
        pdf.page_count(make_pdf(1))
        assert "document" in closed

    def test_render_pages_closes_pages_and_document(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        closed = self._spy(monkeypatch)
        list(pdf.render_pages(make_pdf(2), width=WIDTH))
        assert closed.count("page") == 2
        assert "document" in closed

    def test_abandoning_the_generator_still_closes_the_document(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # 途中で打ち切っても後始末が走ること。
        closed = self._spy(monkeypatch)
        pages = pdf.render_pages(make_pdf(3), width=WIDTH)
        next(pages)
        pages.close()
        assert "document" in closed


class TestMissingDependency:
    def test_reports_how_to_install_pypdfium2(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # sys.modules に None を入れると import が ImportError になる。
        monkeypatch.setitem(sys.modules, "pypdfium2", None)
        with pytest.raises(PdfError, match=r"itpp068\[pdf\]"):
            pdf.page_count(make_pdf(1))


def test_default_threshold_is_higher_than_for_plain_images() -> None:
    # 縮小された PDF の文字は淡く、画像用の既定 (128) では消えてしまう。
    assert pdf.DEFAULT_THRESHOLD > 128
