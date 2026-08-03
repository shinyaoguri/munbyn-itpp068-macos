"""テスト共通のフィクスチャ。"""

from __future__ import annotations

import pytest

from itpp068 import FakeTransport, Printer


def make_pdf(pages: int = 1, width: int = 200, height: int = 300) -> bytes:
    """テスト用の最小構成 PDF を組み立てる。

    各ページの上部に黒い矩形を置く。位置はページごとにずらすので、どのページが
    描画されたかを画素の位置で見分けられる。外部ライブラリに依存せずに済むよう、
    PDF の構造を直接書き出す。
    """
    objects: list[bytes] = []

    def add(body: bytes) -> int:
        objects.append(body)
        return len(objects)  # オブジェクト番号は 1 始まり

    contents = []
    for index in range(pages):
        stream = f"0 0 0 rg {10 + index * 15} {height - 60} 60 40 re f".encode()
        contents.append(
            add(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream))
        )

    pages_number = pages * 2 + 1  # Kids を作る前に Pages の番号が要る
    kids = [
        add(
            b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %d %d] /Contents %d 0 R >>"
            % (pages_number, width, height, contents[index])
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


@pytest.fixture
def pdf_bytes() -> bytes:
    """1 ページの最小 PDF。"""
    return make_pdf(1)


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
