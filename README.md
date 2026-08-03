# munbyn-itpp068-macos

MUNBYN ITPP068（80mm ESC/POS サーマルレシートプリンタ）を macOS から使う Python
ライブラリと CLI。**日本語・QR・バーコード・画像**を、ドライバのインストールなしで
USB 経由から直接印字する。

```python
from itpp068 import Printer

with Printer.open() as p:
    p.text("ご来店ありがとうございます", scale=2, bold=True, align="center")
    p.rule()
    p.text("合計  ￥1,280", align="right")
    p.qr("https://example.com")
    p.feed(3)
    p.cut()
```

```bash
itpp068 text "こんにちは、世界" --scale 2 --align center --cut
```

## 特徴

- **日本語がそのまま印字できる。** 本機の 2 バイト文字モードは GB18030（中国語）系で
  日本語の漢字が化けるため、テキストは Pillow でビットマップに組版してからラスタ画像
  として送る。折り返しと禁則処理（行頭の句読点・閉じ括弧、行末の開き括弧）は自動。
- **ドライバも `sudo` も不要。** libusb 経由で USB バルクエンドポイントへ直接書き込む。
  CUPS へのプリンタ登録も要らない。
- **プリンタの状態が読める。** 用紙切れ・カバー開・カッターエラーを `DLE EOT` で取得する。
- **紙を無駄にしない。** `itpp068 preview` で印字せずに組版結果を画像で確認できる。
- **依存は Pillow と pyusb だけ。** QR・バーコードはプリンタ側が生成するため、
  エンコード用のライブラリを持たない。

## 動作確認済みの環境

| 項目 | 値 |
| --- | --- |
| 機種 | MUNBYN ITPP068（80mm / 203dpi / 576 dots per line） |
| USB VID:PID | `04b8:0e20` — Epson の ID を名乗るクローン実装。`USB Product Name` は `TM-m30-ii` |
| IEEE-1284 Device ID | `MFG:Printer;MDL:POS-80;CMD:ESC/POS;CLS:PRINTER;` |
| USB インタフェース | class 7（Printer）/ bulk OUT `0x02` / bulk IN `0x81`（双方向） |
| OS | macOS（Apple Silicon, Darwin 25） |
| Python | 3.12 以上 |

> **なぜ Epson を名乗るのか**
> この種の POS プリンタは Epson 用ドライバをそのまま使えるよう、USB ディスクリプタに
> Epson の VID/PID を書いている。本ライブラリは VID/PID だけに頼らず、USB プリンタ
> クラス（0x07）のインタフェースを持つデバイスを広く探索する。

## インストール

Homebrew の libusb が必要（pyusb がこれを使う）。

```bash
brew install libusb
```

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
```

接続を確認する。

```bash
.venv/bin/itpp068 devices
```

`USB プリンタ:` の欄に `04b8:0e20 ... 双方向` が出れば準備完了。

## CLI

```bash
itpp068 devices                                  # 認識状況とフォントを表示
itpp068 status                                   # 用紙・カバー・エラーの状態
itpp068 selftest                                 # 全機能のテストページを印字

itpp068 text "こんにちは" --scale 2 --align center --cut
cat memo.txt | itpp068 text -                    # 標準入力から
itpp068 qr "https://example.com" --size 8 --cut
itpp068 barcode 491234567890 --type jan13 --cut  # チェックディジットは自動計算
itpp068 image logo.png --no-dither --cut         # ロゴは誤差拡散なしが綺麗

itpp068 feed 3
itpp068 cut
itpp068 drawer                                   # キャッシュドロアを開く
itpp068 raw < payload.bin                        # 生の ESC/POS を送る

# 印字せずに組版結果を確認する（感熱紙を消費しない）
itpp068 preview text "日本語の折り返しを確認する長い文章です" -o preview.png
```

主なオプション:

| オプション | 説明 |
| --- | --- |
| `--scale N` | 倍率（1..8）。`--font-size` × `--scale` の大きさで描画する |
| `--font-size PX` | 字面サイズ。既定 24px。576 ÷ 24 = 全角 24 文字/行 |
| `--align` | `left` / `center` / `right` |
| `--bold` `--underline` `--invert` | 太字 / 下線 / 白抜き |
| `--cut` `--feed N` | 印字後にカット / 紙送り |
| `--width DOTS` | 印字幅。80mm は 576、58mm は 384 |
| `--serial` | プリンタが複数あるときシリアル番号で選ぶ |
| `--cups-queue` | USB ではなく CUPS の raw キューへ送る |

## ライブラリ

```python
from itpp068 import Printer, TextStyle

with Printer.open() as p:
    p.text("見出し", scale=2, bold=True, align="center", invert=True)
    p.rule(thickness=2)
    p.text("本文。長い日本語も自動で折り返され、禁則処理が効きます。")
    p.image("logo.png", dither=False, align="center")
    p.qr("https://example.com/日本語も可", size=8, error_correction="H")
    p.barcode("491234567890", kind="jan13")
    p.pdf417("PDF417 のデータ")
    p.feed(3)
    p.cut()

    state = p.status()
    print(state.describe(), state.problems())
```

`with` を抜けるときに送信内容をフラッシュして接続を閉じるが、**紙送りやカットは自動では
行わない**（意図しない紙の消費を避けるため）。`p.cut()` を明示的に呼ぶ。

### 印字せずにバイト列を確かめる

```python
from itpp068 import FakeTransport, Printer

fake = FakeTransport()
Printer(fake).text("テスト").cut()
print(fake.data.hex(" "))
```

### 組版だけを行う

```python
from itpp068 import TextStyle, render_text

image = render_text("日本語のテキスト", width=576, style=TextStyle(scale=2))
image.save("preview.png")
```

## 設計上の判断

### 日本語は画像として送る

本機は GB18030（中国語）系の 2 バイト文字しか持たないため、日本語の漢字をテキスト
モードで送ると化ける。そこで Pillow でヒラギノ角ゴシックを使って 576 ドット幅の
ビットマップへ組版し、`GS v 0`（ラスタビットイメージ）で送っている。任意の字形・
任意のレイアウトが確実に出る代わりに、テキストモードより送信バイト数は増える。

フォントは環境変数で差し替えられる。

```bash
export ITPP068_FONT="/path/to/NotoSansJP-Regular.ttf"
export ITPP068_FONT_BOLD="/path/to/NotoSansJP-Bold.ttf"
# TTC のフェイス番号は末尾に付ける: /path/to/font.ttc:2
```

### 揃え位置はホスト側で決める

テキストと画像は印字幅いっぱいのキャンバスに配置してからラスタ化するため、揃え位置が
プリンタの `ESC a` の実装に依存しない。QR・バーコードはプリンタがシンボルを生成する
ため、こちらは `ESC a` を使う。

### トランスポートは 2 系統

既定は **libusb 直結**（`sudo` 不要、双方向でステータスが読める）。libusb が使えない
環境では **CUPS の raw キュー**（`lp -o raw`）へフォールバックする。自動フォールバックの
対象は、接続先 URI からレシートプリンタと判断できるキューだけに限っている
（ESC/POS のバイト列を無関係なプリンタへ流し込むと大量の紙を無駄にするため）。

CUPS 経由を使う場合は、あらかじめ raw キューを登録する。

```bash
sudo lpadmin -p ITPP068 -E -v 'usb://Printer/POS-80?serial=544336595922556306' -m raw
itpp068 --cups-queue ITPP068 text "こんにちは"
```

CUPS 経由は片方向のため、`itpp068 status` は使えない。

## トラブルシューティング

| 症状 | 対処 |
| --- | --- |
| `USB プリンタが見つかりません` | 電源とケーブルを確認し、`itpp068 devices` で認識状況を見る |
| `USB インタフェースを確保できません` | CUPS のジョブが実行中でないか確認する。`lpstat -o` で確認し、`cancel -a` で消す |
| 印字が薄い / かすれる | DIP スイッチ SW-3 で印字濃度を DARK にする。ヘッドの清掃も検討する |
| 右端が切れる | `--width 384`（58mm 設定）を試す。DIP スイッチ SW-3 の 58mm 設定と合っているか確認する |
| 日本語が四角（豆腐）になる | `itpp068 devices` でフォントが検出されているか確認し、無ければ `ITPP068_FONT` を設定する |
| QR が読み取れない | `--size` を大きくする（8 以上を推奨）、`--ec H` で誤り訂正を上げる |
| カッターが動かない | DIP スイッチ SW-1 でカッターが有効になっているか確認する |
| プリンタが応答しなくなった | 電源を切り、FEED ボタンを押しながら電源を入れて 20 秒でリセット |

## 開発

```bash
.venv/bin/pytest              # 実機不要のテスト
.venv/bin/pytest -m hardware  # 実機を使うテスト（1 つだけ感熱紙を消費する）
.venv/bin/ruff check .
.venv/bin/mypy src
```

コマンドの詳細は [docs/escpos-reference.md](docs/escpos-reference.md) を参照。

## ライセンス

MIT
