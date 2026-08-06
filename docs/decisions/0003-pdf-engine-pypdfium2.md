# 0003. PDF の描画エンジンに pypdfium2 を採用し、任意依存に置く

## 状態

有効 (2026-08-03 決定)

## 文脈

PDF を印字するにはページをラスタ画像へ描画する必要がある。Python から使える
主な選択肢は次のとおり。

| 候補 | ライセンス | 外部バイナリ |
| --- | --- | --- |
| `PyMuPDF` (MuPDF) | AGPL-3.0 (商用ライセンス別売) | 不要 |
| `pdf2image` (poppler) | poppler の別途導入が必要 | **必要** |
| `pypdfium2` (PDFium) | BSD-3-Clause / Apache-2.0 | 不要 |

本プロジェクトは MIT で配布している。AGPL の依存を必須にすると、利用者側の配布条件を
縛ってしまう。また `brew install poppler` のような追加手順は、macOS の非開発者にも
使ってほしいという本プロジェクトの目的と噛み合わない。

一方、PDF を刷らない用途 (テキスト・画像・QR) では PDF エンジンは丸ごと不要で、
そのために数十 MB の wheel を必ず入れさせるのは重い。

## 決定

**描画には `pypdfium2` を使う。** Chrome の PDF エンジン (PDFium) のラッパーで、
BSD-3-Clause / Apache-2.0 かつ外部バイナリ不要の自己完結した wheel が配布されている。

**必須依存にはせず `[pdf]` の extras に置く。** 必須依存は `pillow` と `pyusb` だけに保つ。
未導入で PDF を刷ろうとしたときは、traceback ではなく
「PDF の印字には pypdfium2 が必要です」という導入案内を出す。

## 影響

- MIT のまま配布できる。利用者のライセンス条件を縛らない
- インストール手順が 2 通りになる (`pip install itpp068` / `pip install 'itpp068[pdf]'`)。
  README とトラブルシューティングの両方で案内している
- **PyMuPDF へ乗り換えてはいけない。** 性能や機能で優位に見えても AGPL の制約は残る。
  乗り換えるならこの ADR を廃止し、ライセンス方針ごと決め直す
- `pypdfium2` は `dev` extras にも入れてある (CI で PDF のテストを回すため)
- mypy には型情報が無いため `[[tool.mypy.overrides]]` で `ignore_missing_imports` にしている
