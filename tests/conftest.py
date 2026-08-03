"""テスト共通のフィクスチャ。"""

from __future__ import annotations

import pytest

from itpp068 import FakeTransport, Printer


def make_pdf(
    pages: int = 1,
    width: int = 200,
    height: int = 300,
    *,
    vary_content_width: bool = False,
    vary_page_size: bool = False,
) -> bytes:
    """テスト用の最小構成 PDF を組み立てる。

    各ページの上部に黒い矩形を置く。位置はページごとにずらすので、どのページが
    描画されたかを画素の位置で見分けられる。外部ライブラリに依存せずに済むよう、
    PDF の構造を直接書き出す。

    Args:
        pages: ページ数。
        width: ページ幅 (pt)。
        height: ページ高さ (pt)。
        vary_content_width: 矩形の幅もページごとに変える。余白の切り詰めを
            ページ共通にしているか、ページ単位にしているかを見分けるのに使う。
        vary_page_size: ページの寸法自体をページごとに変える。寸法が揃っていない
            PDF で切り出し範囲を共通化してしまわないかを見分けるのに使う。
    """
    objects: list[bytes] = []

    def add(body: bytes) -> int:
        objects.append(body)
        return len(objects)  # オブジェクト番号は 1 始まり

    page_sizes = [
        (width + index * 120 if vary_page_size else width, height)
        for index in range(pages)
    ]

    contents = []
    for index in range(pages):
        rect_width = 40 + index * 40 if vary_content_width else 60
        stream = (
            f"0 0 0 rg {10 + index * 15} {height - 60} {rect_width} 40 re f".encode()
        )
        contents.append(
            add(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream))
        )

    pages_number = pages * 2 + 1  # Kids を作る前に Pages の番号が要る
    kids = [
        add(
            b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %d %d] /Contents %d 0 R >>"
            % (pages_number, page_sizes[index][0], page_sizes[index][1], contents[index])
        )
        for index in range(pages)
    ]
    assert add(
        b"<< /Type /Pages /Kids [%s] /Count %d >>"
        % (b" ".join(b"%d 0 R" % kid for kid in kids), pages)
    ) == pages_number
    root = add(b"<< /Type /Catalog /Pages %d 0 R >>" % pages_number)

    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    out += b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        root,
        xref,
    )
    return bytes(out)


def make_pdf_with_image(
    *,
    width: int = 200,
    height: int = 300,
    box: tuple[int, int, int, int] = (20, 180, 120, 260),
    marker: bool = True,
) -> bytes:
    """埋め込み画像を 1 つ持つ 1 ページの PDF を組み立てる。

    領域別の二値化を試すために、階調を持つ小さなグレースケール画像を置く。

    Args:
        width: ページ幅 (pt)。
        height: ページ高さ (pt)。
        box: 画像を置く矩形 ``(left, bottom, right, top)``。PDF の座標 (左下原点)。
        marker: 画像とは別に黒い矩形も置く。``False`` にすると画像だけのページに
            なるので、余白の切り詰め範囲が画像の位置と一致する。
    """
    left, bottom, right, top = box
    # 横方向のグラデーション。中間調があるので、しきい値では潰れディザでは残る。
    img_w, img_h = 16, 16
    samples = bytes(
        round(x * 255 / (img_w - 1)) for _ in range(img_h) for x in range(img_w)
    )
    # ASCIIHexDecode にしておくと生バイトを避けられて壊れにくい。
    hex_data = samples.hex().encode() + b">"

    objects: list[bytes] = []

    def add(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    image_obj = add(
        b"<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceGray"
        b" /BitsPerComponent 8 /Filter /ASCIIHexDecode /Length %d >>\nstream\n%s\nendstream"
        % (img_w, img_h, len(hex_data), hex_data)
    )
    marker_op = f"0 0 0 rg 10 {height - 40} 40 20 re f " if marker else ""
    stream = (
        f"{marker_op}"
        f"q {right - left} 0 0 {top - bottom} {left} {bottom} cm /Im0 Do Q"
    ).encode()
    content = add(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream))
    # 画像・内容・ページ を作った次が Pages なので 4 番になる (Kids より先に番号が要る)。
    pages_number = 4
    page = add(
        b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %d %d] /Contents %d 0 R"
        b" /Resources << /XObject << /Im0 %d 0 R >> >> >>"
        % (pages_number, width, height, content, image_obj)
    )
    assert add(b"<< /Type /Pages /Kids [%d 0 R] /Count 1 >>" % page) == pages_number
    root = add(b"<< /Type /Catalog /Pages %d 0 R >>" % pages_number)

    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    out += b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        root,
        xref,
    )
    return bytes(out)


@pytest.fixture
def pdf_bytes() -> bytes:
    """1 ページの最小 PDF。"""
    return make_pdf(1)


@pytest.fixture
def pdf_with_image() -> bytes:
    """埋め込み画像を 1 つ持つ PDF。"""
    return make_pdf_with_image()


@pytest.fixture
def pdf_path(tmp_path, pdf_bytes: bytes):  # type: ignore[no-untyped-def]
    """1 ページの最小 PDF を書き出したパス。"""
    path = tmp_path / "sample.pdf"
    path.write_bytes(pdf_bytes)
    return path


@pytest.fixture
def transport() -> FakeTransport:
    """書き込まれたバイト列を記録するトランスポート。"""
    return FakeTransport()


@pytest.fixture
def printer(transport: FakeTransport) -> Printer:
    """``FakeTransport`` に繋がった、初期化コマンドを送っていないプリンタ。"""
    return Printer(transport)
