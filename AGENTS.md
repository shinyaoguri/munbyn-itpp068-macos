# AGENTS.md

MUNBYN ITPP068 (80mm ESC/POS サーマルレシートプリンタ) を macOS から使う Python
ライブラリ + CLI。このファイルは**このリポジトリ固有の文脈**だけを書く。

<!-- repo-core:begin sha256=db4c0334333a 生成物。直すのは shinyaoguri/claude-plugins の plugins/repo-standards/core/core.md -->
## 共通の核

shinyaoguri のリポジトリに共通する最低限の規約。**食い違うときは、この節の外に書いたリポ固有の規約が優先する。**

1. 変更は Issue から始め、PR 本文の `Closes #N` で閉じる (コミット側に書くと squash で消える)。閉じる Issue が無い例外には `no-issue` ラベルを付ける。CI が紐づけを見ていないリポでは任意
2. main へは PR と CI を通してだけ入れる。直接 push・force push・検査の迂回をしない
3. ブランチは `<type>/<短い説明>`。PR タイトルとコミットは Conventional Commits (`<type>(<scope>): <要約>`。type は feat / fix / docs / refactor / test / chore / ci / perf / build)。squash merge なので、PR タイトルがそのまま履歴になる
4. 1 PR は 1 つの説明で筋が通る範囲にする。途中で見つけた問題は、根本原因が同じなら同じ PR で直し、違えば起票する
5. 着手したら Issue に `status: in progress` を付け、merge か中断で外す
6. プラン・経過・決定は、会話や記憶ではなく Issue / PR に残す。PR 本文には目的・変更点・確認方法を書く
7. 恒久的な設計判断は ADR に書く。置き場は既にある所 (無ければ `docs/decisions/`)、新しい番号はその決定を扱う Issue の番号にする
8. バグ修正は、失敗する再現テストを先に書く
9. 新しいゲート・フック・ラベル・ワークフローは、塞ぐ実害を Issue で示せるときだけ足す
10. 秘密情報・個人情報・実データを、コミットにも投稿にも載せない
11. エージェントの投稿と、新しく作る Issue / PR の本文には、末尾にエージェント名とモデルの署名を付ける
12. PR 本文が揃い、必須チェックがあるリポでは、指示を待たず `gh pr merge --auto --squash` を掛けてよい。人の判断を待つ PR は Draft にして、理由を先頭に書く
<!-- repo-core:end -->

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
