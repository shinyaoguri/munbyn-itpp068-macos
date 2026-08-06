# CLAUDE.md

MUNBYN ITPP068 (80mm ESC/POS サーマルレシートプリンタ) を macOS から使う Python
ライブラリ + CLI。このファイルは**このリポジトリ固有の文脈**だけを書く。

## 検証コマンド

仮想環境を有効にしてから実行する (`(.venv)` がプロンプトに付いていること)。

```bash
source .venv/bin/activate
pip install -e '.[dev]'

pytest          # 実機不要。既定で -m 'not hardware'
ruff check .
mypy src        # strict。対象は src のみ (tests は対象外)
```

**`pytest -m hardware` は実行しない。** 実機が USB 接続されている必要があり、
感熱紙を実際に消費する。実機確認が要る変更はユーザーに依頼し、結果を PR 本文へ書く。

## 設計の前提 (壊すと静かに壊れるもの)

- **日本語はテキストモードで送らない。** 本機の 2 バイト文字は GB18030 (中国語) 系で
  漢字が化ける。Pillow で 576 ドット幅に組版し `GS v 0` (ラスタ) で送る
  ([ADR 0001](docs/decisions/0001-japanese-text-as-raster.md))
- **印字幅は `raster.PRINT_WIDTH_DOTS` (576) を必ず経由する。** 幅を超えた行は
  ラスタ化で無言で切り落とされ、文字が消える。58mm 設定は 384
- **`GS v 0` のビットは 1 = 黒**、Pillow のモード `"1"` は 1 = 白。パッキング後に
  全バイトを反転している。ここを直すときは `tests/test_raster.py` を先に見る
- **禁則処理はぶら下げでなく追い出し**。ぶら下げは印字幅を超えうるため採用しない
- **揃え位置はホスト側**でキャンバスに配置して決める。`ESC a` を使うのは
  プリンタ側がシンボルを生成する QR・バーコードだけ

## 依存の方針

- 必須依存は `pillow` と `pyusb` だけ。CLI は標準ライブラリの argparse のみで書く
- PDF は `[pdf]` extras (`pypdfium2`)。**PyMuPDF は AGPL のため採用しない**
  ([ADR 0003](docs/decisions/0003-pdf-engine-pypdfium2.md))
- 新しい必須依存を足す前に ADR を書く

## 環境まわりの注意

- フォントは macOS のヒラギノが既定、CI (ubuntu) では Noto CJK にフォールバックする。
  CI の job には `fonts-noto-cjk` の導入ステップが要る (無いと組版テストが落ちる)
- `ITPP068_FONT` / `ITPP068_FONT_BOLD` でフォントを上書きできる
- ruff の `RUF001` / `RUF002` / `RUF003` (紛らわしい全角文字) は無効化している。
  禁則文字集合や日本語メッセージの大半に当たるため
- 実機は Epson の VID/PID (`04b8:0e20`) を名乗るクローン。VID/PID だけに頼らず
  USB プリンタクラス (0x07) で広く列挙してから既知の ID を優先する

## テストの書き方

- トランスポートは `FakeTransport` を使い、送信バイト列を検査する。実機は要らない
- `tests/conftest.py` の `make_pdf()` が外部依存なしでテスト用 PDF を組み立てる
- 実機が要るテストだけ `tests/hardware/` に置き `@pytest.mark.hardware` を付ける
- shell スクリプト (`scripts/`) にも判定テストを置き、CI から回す

## 記録の置き場

- 設計判断: `docs/decisions/` (ADR)。実装と乖離したら状態を更新する
- ESC/POS コマンドの仕様と実測値: `docs/escpos-reference.md`
- 使い方・トラブルシューティング: `README.md`
- 残タスク・調査の中間所見: GitHub Issue (このリポの Issue は有効)
