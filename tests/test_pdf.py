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
        page = next(
            iter(pdf.render_pages(make_pdf(1, 200, 300), width=WIDTH, trim=False))
        )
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
        upright = next(
            iter(pdf.render_pages(make_pdf(1, 200, 300), width=WIDTH, trim=False))
        )
        turned = next(
            iter(
                pdf.render_pages(
                    make_pdf(1, 200, 300), width=WIDTH, rotation=90, trim=False
                )
            )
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
            iter(
                pdf.render(
                    make_pdf_with_image(width=200, height=300),
                    width=WIDTH,
                    trim=False,
                )
            )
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


class TestTrim:
    """ページ余白の切り詰め。

    A4 の文書は左右に 15mm 前後の余白があり、そのまま 80mm 幅へ収めると
    印字できる幅の 1〜2 割を白紙が占めてしまう。
    """

    @staticmethod
    def margins(width: int = 40, height: int = 60) -> bytes:
        """上下左右に大きな余白があり、中央にだけ描画があるページ。"""
        # make_pdf は左上に矩形を置くので、余白の大きいページを別に作る。
        return make_pdf_with_image(
            width=200, height=300, box=(60, 120, 60 + width, 120 + height)
        )

    def test_trimming_enlarges_the_content(self) -> None:
        source = self.margins()
        untrimmed = next(iter(pdf.render(source, width=WIDTH, trim=False))).image
        trimmed = next(iter(pdf.render(source, width=WIDTH, trim=True))).image
        # 幅は印字幅に揃うので、拡大したぶん高さが伸びる。
        assert trimmed.height > untrimmed.height

    def test_trimming_is_on_by_default(self) -> None:
        source = self.margins()
        default = next(iter(pdf.render(source, width=WIDTH))).image
        trimmed = next(iter(pdf.render(source, width=WIDTH, trim=True))).image
        assert default.size == trimmed.size

    def test_trimmed_output_has_ink_at_both_edges(self) -> None:
        # 切り詰めた結果、左右の端まで内容が来ていること。
        page = next(iter(pdf.render(self.margins(), width=WIDTH, trim=True))).image
        columns = [
            x
            for x in range(page.width)
            if any(page.getpixel((x, y)) < 245 for y in range(page.height))
        ]
        assert min(columns) < WIDTH * 0.03
        assert max(columns) > WIDTH * 0.97

    def test_margin_dots_keeps_white_space(self) -> None:
        source = self.margins()
        tight = next(iter(pdf.render(source, width=WIDTH, trim=True))).image
        loose = next(
            iter(pdf.render(source, width=WIDTH, trim=True, margin_dots=40))
        ).image
        # 余白を残したぶん内容は小さくなる (同じ幅により多くを詰め込むため)。
        assert loose.height < tight.height

    def test_rejects_negative_margin(self) -> None:
        with pytest.raises(PdfError, match="margin_dots"):
            list(pdf.render(make_pdf(1), margin_dots=-1))

    def test_photo_boxes_follow_the_crop(self) -> None:
        """切り詰めで原点がずれるので、埋め込み画像の位置も追従しなければならない。

        画像だけが描かれたページなら、切り詰めた結果は画像そのものになる。
        よって矩形の左上は出力の左上に来るはずで、ずれていればすぐ分かる。

        テスト画像は右へ向かって白へ抜けるグラデーションなので、右端の淡い部分は
        余白として切り落とされる (仕様どおり)。そのぶん右辺だけは出力より外側になる。
        上下と左辺は、取りこぼし防止の 1 画素ぶんの余裕を除いて出力と一致する。
        """
        source = make_pdf_with_image(box=(20, 180, 120, 260), marker=False)
        page = next(iter(pdf.render(source, width=WIDTH, trim=True)))
        left, top, right, bottom = page.photo_boxes[0]
        assert left == pytest.approx(0, abs=8)
        assert top == pytest.approx(0, abs=8)
        assert bottom == pytest.approx(page.image.height, abs=8)
        assert right >= page.image.width

    def test_photo_boxes_stay_on_the_image_after_trimming(self) -> None:
        # 別の描画があるページでも、矩形の中身が階調画像であること。
        page = next(iter(pdf.render(make_pdf_with_image(), width=WIDTH, trim=True)))
        inside = page.image.crop(page.photo_boxes[0])
        assert sum(inside.histogram()[40:216]) > 0
        # 矩形の外 (余白側) には階調が無い。
        outside = page.image.crop((0, 0, page.image.width, max(1, page.photo_boxes[0][1])))
        assert sum(outside.histogram()[40:216]) < sum(inside.histogram()[40:216])


class TestRotateCrop:
    """``crop`` は回転後の座標系で解釈されるため、指定を回す必要がある。

    間違えると pypdfium2 が「Crop exceeds page dimensions」で失敗するか、
    意図しない辺が切り落とされる。
    """

    def test_no_rotation_passes_through(self) -> None:
        assert pdf.rotate_crop((1, 2, 3, 4), 0) == (1, 2, 3, 4)

    @pytest.mark.parametrize(
        ("rotation", "expected"),
        [(90, (2, 3, 4, 1)), (180, (3, 4, 1, 2)), (270, (4, 1, 2, 3))],
    )
    def test_quarter_turns_shift_the_edges(
        self, rotation: int, expected: tuple[int, ...]
    ) -> None:
        assert pdf.rotate_crop((1, 2, 3, 4), rotation) == expected

    def test_four_quarter_turns_return_to_the_start(self) -> None:
        crop = (1.0, 2.0, 3.0, 4.0)
        turned = crop
        for _ in range(4):
            turned = pdf.rotate_crop(turned, 90)
        assert turned == crop

    @pytest.mark.parametrize("rotation", [0, 90, 180, 270])
    def test_trimming_reaches_both_edges_at_every_rotation(self, rotation: int) -> None:
        source = make_pdf_with_image(width=200, height=300, box=(60, 120, 100, 180))
        page = next(
            iter(pdf.render(source, width=WIDTH, rotation=rotation, trim=True))
        ).image
        columns = [
            x
            for x in range(page.width)
            if any(page.getpixel((x, y)) < 245 for y in range(page.height))
        ]
        assert min(columns) < WIDTH * 0.03
        assert max(columns) > WIDTH * 0.97

    def test_uniform_crop_across_pages_of_the_same_size(self) -> None:
        """ページごとに切り詰めると、同じ資料なのに文字の大きさがばらつく。

        ページの寸法が揃っているなら、全ページ共通の切り出し範囲を使う。
        """
        source = make_pdf(3, vary_content_width=True)

        # ページを個別に指定すれば、内容の幅に応じて拡大率が変わる。
        individually = {
            next(iter(pdf.render(source, width=WIDTH, pages=[number]))).image.size
            for number in (1, 2, 3)
        }
        assert len(individually) > 1, "テスト用 PDF の内容幅が揃ってしまっている"

        # まとめて刷ると共通の切り出しになり、大きさが揃う。
        together = {page.image.size for page in pdf.render(source, width=WIDTH)}
        assert len(together) == 1

    def test_pages_of_different_sizes_are_trimmed_individually(self) -> None:
        """寸法が違うページを共通の切り出し範囲でまとめてはいけない。

        小さいページに大きいページの範囲を当てると、切り落とし量がページを
        はみ出して pypdfium2 が「Crop exceeds page dimensions」で失敗する。
        """
        source = make_pdf(3, vary_page_size=True)
        pages = list(pdf.render(source, width=WIDTH))
        assert len(pages) == 3
        # ページごとに切り詰めるので、内容の位置が違えば出力の高さも揃わない。
        assert len({page.image.size for page in pages}) > 1

    def test_selected_pages_decide_the_common_crop(self) -> None:
        # 共通化の範囲は「印字するページ」だけ。刷らないページの余白に引きずられない。
        source = make_pdf(3, vary_content_width=True)
        narrow = next(iter(pdf.render(source, width=WIDTH, pages=[1]))).image
        with_wide = next(
            iter(pdf.render(source, width=WIDTH, pages=[1, 3]))
        ).image
        assert narrow.size != with_wide.size

    def test_blank_pages_do_not_break_trimming(self) -> None:
        blank = make_pdf_with_image(box=(0, 0, 0, 0))
        assert next(iter(pdf.render(blank, width=WIDTH, trim=True))).image.width == WIDTH


class TestResourceCleanup:
    """開いた PDF を閉じないと、pypdfium2 が終了時に警告を出す。"""

    opened = 0

    def _spy(self, monkeypatch: pytest.MonkeyPatch) -> list[str]:
        closed: list[str] = []
        original_open = pdf._open
        self.opened = 0
        spy = self

        def wrapped(source: object, password: object) -> object:
            document = original_open(source, password)  # type: ignore[arg-type]

            class Watched:
                def __len__(self) -> int:
                    return len(document)

                def __getitem__(self, index: int) -> object:
                    page = document[index]
                    spy.opened += 1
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
        # 切り詰めの下見でもページを開くため、枚数ではなく「開いたら必ず閉じる」を見る。
        assert closed.count("page") == self.opened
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
