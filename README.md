# munbyn-itpp068-macos

MUNBYN ITPP068（80mm ESC/POS サーマルレシートプリンタ）を macOS から使う Python
ライブラリと CLI。**PDF・画像・日本語テキスト・QR・バーコード**を、ドライバの
インストールなしで USB 経由から直接印字する。

いちばん簡単な使い方は、ファイルを渡すだけ（[インストール](#インストール)を済ませた
ターミナルで実行する）。

```bash
itpp068 print report.pdf      # PDF・画像・テキストを判別して印字してカットする
```

```python
import itpp068

itpp068.print_file("report.pdf")
itpp068.print_text("こんにちは、世界")
```

細かく組みたいときは `Printer` を使う。

```python
from itpp068 import Printer

with Printer.open() as p:
    p.text("ご来店ありがとうございます", scale=2, bold=True, align="center")
    p.rule()
    p.qr("https://example.com")
    p.feed(3)
    p.cut()
```

## 目次

- [この README の読み方](#この-readme-の読み方) / [特徴](#特徴) / [動作確認済みの環境](#動作確認済みの環境) / [インストール](#インストール)
- [とりあえず刷る](#とりあえず刷る) — [CLI の print](#cli-の-print) / [1 行で刷る](#1-行で刷る) / [PDF の勘どころ](#pdf-の勘どころ)
- [CLI](#cli)
- [ライブラリ](#ライブラリ) — [テキスト](#テキストを印字する) / [フォントを変える](#フォントを変える) / [画像](#画像を印字する) / [PDF](#pdf-を印字する) / [QR・バーコード](#qrとバーコードを印字する) / [紙送りとカット](#紙送りとカット) / [ステータス](#ステータスを調べる)
- [細かいデザインをする](#細かいデザインをする)
- [設計上の判断](#設計上の判断) / [トラブルシューティング](#トラブルシューティング) / [開発](#開発)

## この README の読み方

コード例には 2 種類ある。**どちらもターミナルから始める**が、置き場所が違う。

| 種類 | 何をするか |
| --- | --- |
| `bash` のブロック | **ターミナルに貼り付けて Enter。** `itpp068 …` で始まる行がこれ |
| `python` のブロック | **`.py` ファイルに保存して、ターミナルから実行する** |

Python の例は、たとえば `hello.py` という名前で保存して、同じターミナルで実行する。

```bash
python hello.py
```

どちらも、[インストール](#インストール)で作った仮想環境が**有効になっているターミナル**
（プロンプトの先頭に `(.venv)` が付いている状態）で実行する。付いていないと
`command not found: itpp068` や `ModuleNotFoundError: No module named 'itpp068'`
になる。

## 特徴

- **ファイルを渡すだけで刷れる。** `itpp068 print` は PDF・画像・テキストを中身から
  判別して、それぞれに適した設定で印字する。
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

macOS の**ターミナル**（`アプリケーション` → `ユーティリティ` → `ターミナル.app`）を開いて、
1 から順に実行する。

**1. libusb を入れる** — pyusb が USB へ直接書き込むために使う。

```bash
brew install libusb
```

`command not found: brew` になるなら、先に [brew.sh](https://brew.sh) の手順で
Homebrew を入れる。

**2. このリポジトリを取得して、その中へ移動する**

```bash
git clone https://github.com/shinyaoguri/munbyn-itpp068-macos.git
cd munbyn-itpp068-macos
```

**3. 仮想環境（venv）を作って有効化する** — このプロジェクト専用の Python 環境を作り、
ターミナルをその環境に切り替える。

```bash
python3 -m venv .venv
source .venv/bin/activate
```

`source` を実行するとプロンプトの先頭に `(.venv)` が付く。

```
(.venv) username@Mac munbyn-itpp068-macos %
```

**この `(.venv)` が付いている間だけ `itpp068` コマンドと `import itpp068` が使える。**

**4. インストールする**

```bash
pip install -e '.[pdf]'    # PDF を刷らないなら '.' だけでよい
```

**5. 接続を確認する** — `USB プリンタ:` の欄に `04b8:0e20 ... 双方向` が出れば準備完了。

```bash
itpp068 devices
```

| extras | 追加されるもの |
| --- | --- |
| （なし） | テキスト・画像・QR・バーコード |
| `[pdf]` | PDF の印字（`pypdfium2`） |
| `[dev]` | 上記すべて + pytest / ruff / mypy |

### ターミナルを開き直したら、毎回 activate する

`(.venv)` はターミナルのウィンドウ／タブごとの状態で、閉じると消える。新しく開いたら、
リポジトリへ移動して有効化し直す。**インストール（1〜4）は繰り返さなくてよい。**

```bash
cd ~/munbyn-itpp068-macos     # clone した場所
source .venv/bin/activate
```

元に戻すときは `deactivate`。

1 回きりの実行なら、有効化の代わりにフルパスで呼んでもよい。こちらは `(.venv)` が
付いていなくても動く。

```bash
~/munbyn-itpp068-macos/.venv/bin/itpp068 devices
```

## とりあえず刷る

### CLI の print

ターミナルでの作業。`itpp068 print` はファイルの**中身**を見て種類を判別する。拡張子が無くても、
拡張子が実態と食い違っていても正しく扱える。

```bash
itpp068 print report.pdf          # PDF
itpp068 print photo.jpg           # 画像
itpp068 print memo.txt            # テキスト（UTF-8 / Shift_JIS）

itpp068 print report.pdf --pages 1-3,5   # ページを選ぶ
itpp068 print slides.pdf --rotate 90     # 横長の資料を回して大きく刷る
itpp068 print paper.pdf --photo-gamma 2.2 # 写真をもっと明るく
itpp068 print report.pdf --threshold 210 # 文字が薄いとき濃くする
itpp068 print report.pdf --no-cut        # カットしない
```

他のサブコマンドと違い、`print` は**既定で紙送りとカットまで行う**（「とりあえず
刷る」ためのコマンドなので）。抑止するには `--no-cut` / `--feed 0` を使う。

刷る前に確認したいときは `preview`。全ページを縦に連結した 1 枚の画像になる。

```bash
itpp068 preview pdf report.pdf --pages 1-2 --rotate 90 -o check.png
```

### 1 行で刷る

ここからは Python での作業。接続・紙送り・カット・後始末をまとめて行う。

```python
import itpp068

itpp068.print_file("report.pdf")
itpp068.print_file("report.pdf", pages="1-3", rotation=90)
itpp068.print_file("photo.jpg")
itpp068.print_text("こんにちは、世界", scale=2, align="center")

itpp068.print_file("report.pdf", cut=False, feed=0)   # 続けて何か刷りたいとき
```

この内容を `hello.py` に保存して、`(.venv)` の付いたターミナルで実行する。

```bash
python hello.py
```

種類ごとの既定値は自動で選ばれる。

| 種類 | 二値化 | しきい値 |
| --- | --- | --- |
| PDF | 文字はしきい値、埋め込み画像は Atkinson ディザ（[後述](#文字と写真は自動で使い分けられる)） | 190 |
| 画像 | Atkinson ディザ | 128 |
| テキスト | （組版してから単純二値化） | — |

### PDF の勘どころ

**A4 を 80mm 幅に収めると約 1/3 に縮む。** 10pt の本文は 3.4pt 相当になり、
203dpi では約 10 ドットの高さになる。読めはするが余裕はない。

- **ページ余白は既定で切り詰める。** A4 の文書は左右に 15mm 前後の余白があり、
  そのまま収めると印字幅の 1〜2 割を白紙が占める。実際の論文 PDF では左右
  14.7mm ずつを除去でき、文字が **1.16 倍**になった。`--no-trim` で無効化できる
- **横長の資料は `--rotate 90`。** 幅いっぱいに使えるので文字が大きくなる
- **文字が消えるなら `--threshold` を上げる。** 縮小後の文字はアンチエイリアスで
  淡い灰色になるため、画像用の既定 128 では消える。PDF の既定を 190 にしているのは
  そのため（実測で 128 はほぼ判読不能、160 で部分的に欠け、190 で安定）
- **必要なページだけ刷る。** `--pages 1-3,5`。全ページ刷ると紙をかなり使う

#### 余白の切り詰め

ページに設定された CropBox ではなく、**実際に何か描かれている範囲**を見て切り詰める。
粗い解像度で一度描画し、白でない画素の外接矩形を取る方式なので、余白がどう設定されて
いても効く。

```bash
itpp068 print report.pdf                   # 既定で切り詰める
itpp068 print report.pdf --margin 16       # 左右に 2mm ほど余白を残す
itpp068 print report.pdf --no-trim         # ページ全体を紙幅に収める
```

ページの寸法が揃っていれば、**印字するページ全体で共通の切り出し範囲**を使う。
ページごとに切り詰めると、同じ資料なのにページによって文字の大きさが変わってしまう
ため。寸法が揃っていない PDF はページ単位で切り詰める。

共通化の範囲は `--pages` で選んだページだけなので、刷らないページの余白には
引きずられない。

#### 文字と写真は自動で使い分けられる

文字を読ませるにはしきい値で切る必要があるが、同じ処理を写真にかけると真っ黒に
潰れる。逆に写真向けの誤差拡散を小さな文字にかけると滲んで読めなくなる。

そこで **PDF に埋め込まれた画像の位置を PDFium から取得し、その矩形だけディザを
かけて、残りはしきい値で処理する**。位置は見た目からの推測ではなく PDF が保持して
いる実際の値なので、文字と写真の境目で取り違えることがない。

```bash
itpp068 print paper.pdf                        # 既定で領域別
itpp068 print paper.pdf --photo-gamma 2.2      # 写真をもっと明るく
itpp068 print paper.pdf --photo-dither bayer   # 写真の網点を規則的に
itpp068 print scan.pdf --dither atkinson       # ページ全体を同じ方式で処理
```

| オプション | 既定 | 説明 |
| --- | --- | --- |
| `--photo-dither` | `atkinson` | 画像の二値化方式 |
| `--photo-gamma` | `1.8` | 画像のガンマ。黒く沈むなら上げる |
| `--photo-sharpen` | `0.8` | 画像の輪郭強調 |
| `--no-trim` | — | ページ余白を切り詰めない |
| `--margin DOTS` | `0` | 切り詰めたあとに残す余白（8 ドット ≒ 1mm）|
| `--dither` | （領域別） | 指定するとページ全体をその方式で処理する |

写真向けの既定値（Atkinson / ガンマ 1.8 / シャープ 0.8）は、実機で 6 通りを刷り
比べて選んだもの。画面上より紙の上のほうが全体に暗く沈むため、ガンマは強めがよく出る。
画像ファイルを `print` で刷るときも同じ設定が使われる。

スキャンした PDF はページ全体が 1 枚の画像なので、領域別でも結果は変わらない
（ページ全体がディザになる）。

`--rotate` を指定すると回転後の座標対応を保証できないため、領域別は効かず
ページ全体が同じ処理になる。

## CLI

ターミナルでの作業。`(.venv)` が付いた状態で実行する（[インストール](#インストール)）。

```bash
itpp068 devices                                  # 認識状況とフォントを表示
itpp068 status                                   # 用紙・カバー・エラーの状態
itpp068 selftest                                 # 全機能のテストページを印字

itpp068 print report.pdf                         # 種類を判別してそのまま印字
itpp068 text "こんにちは" --scale 2 --align center --cut
cat memo.txt | itpp068 text -                    # 標準入力から
itpp068 text "明朝で印字" --font "/System/Library/Fonts/ヒラギノ明朝 ProN.ttc"
itpp068 qr "https://example.com" --size 8 --cut
itpp068 barcode 491234567890 --type jan13 --cut  # チェックディジットは自動計算
itpp068 image photo.jpg --gamma 1.5 --cut        # 写真は暗ければガンマを上げる
itpp068 image logo.png --no-dither --cut         # ロゴはディザなしが綺麗

itpp068 feed 3
itpp068 cut
itpp068 drawer                                   # キャッシュドロアを開く
itpp068 raw < payload.bin                        # 生の ESC/POS を送る

# 印字せずに組版結果を確認する（感熱紙を消費しない）
itpp068 preview text "日本語の折り返しを確認する長い文章です" -o preview.png
itpp068 preview image logo.png -o preview.png    # 二値化の結果を確認
itpp068 preview pdf report.pdf -o preview.png    # 全ページを縦に連結
```

### `print` のオプション

| オプション | 説明 |
| --- | --- |
| `--pages SPEC` | PDF のページ指定（`1-3,5`）。PDF 以外に指定するとエラー |
| `--rotate {0,90,180,270}` | PDF の回転角 |
| `--password PW` | 暗号化された PDF のパスワード |
| `--dither METHOD` | ページ全体をこの方式で処理する。省略時、PDF は領域別 |
| `--photo-dither` / `--photo-gamma` / `--photo-sharpen` | PDF 内の画像の扱い（[詳細](#文字と写真は自動で使い分けられる)）|
| `--threshold N` | 二値化しきい値。既定は種類ごと（PDF 190 / 画像 128）|
| `--font-size PX` | テキストファイルの字面サイズ |
| `--align` | 画像の揃え位置 |
| `--feed N` | 印字後に送る行数（既定 3）|
| `--no-cut` | 印字後にカットしない（既定はカットする）|

### 共通オプション

| オプション | 説明 |
| --- | --- |
| `--width DOTS` | 印字幅。80mm は 576（既定）、58mm は 384 |
| `--serial SERIAL` | プリンタが複数あるときシリアル番号で選ぶ |
| `--cups-queue NAME` | USB ではなく CUPS の raw キューへ送る |

### `text` / `preview text` のオプション

| オプション | 説明 |
| --- | --- |
| `--scale N` | 倍率（1..8）。`--font-size` × `--scale` の大きさで描画する |
| `--font-size PX` | 字面サイズ。既定 24px |
| `--font PATH[:INDEX]` | 使うフォント。TTC は `:2` のようにフェイス番号を付ける |
| `--bold` | 太字（1 段重いウェイトのフォントを使う） |
| `--underline` | 下線 |
| `--invert` | 黒地に白抜き |
| `--align` | `left` / `center` / `right` |
| `--line-spacing N` | 行送りの倍率（既定 1.25） |
| `--feed N` `--cut` | 印字後に紙送り / カット |

## ライブラリ

### テキストを印字する

```python
from itpp068 import Printer

with Printer.open() as p:
    p.text("見出し", scale=2, bold=True, align="center")
    p.text("本文。長い日本語も自動で折り返され、禁則処理が効きます。")
    p.text("右寄せ", align="right")
    p.text("黒地に白抜き", invert=True, align="center")
    p.text("下線つき", underline=True)
    p.feed(3)
    p.cut()
```

`\n` は強制改行になる。それ以外は印字幅に合わせて自動で折り返す。

#### スタイル

| 引数 | 既定 | 説明 |
| --- | --- | --- |
| `font_size` | `24` | 字面の高さ（ピクセル）。全角 1 文字の幅とほぼ等しい |
| `scale` | `1` | 倍率（1..8）。`font_size * scale` の大きさで描画する |
| `bold` | `False` | 太字。ヒラギノ W3 → W6 のように 1 段重いウェイトへ切り替える |
| `underline` | `False` | 下線 |
| `align` | `"left"` | `left` / `center` / `right` |
| `line_spacing` | `1.25` | 行送りの倍率 |
| `invert` | `False` | 黒地に白抜き |
| `font` | `None` | 使うフォント（後述） |

同じスタイルを何度も使うなら `TextStyle` にまとめる。

```python
from itpp068 import Printer, TextStyle

HEADING = TextStyle(font_size=32, bold=True, align="center", invert=True)
BODY = TextStyle(font_size=24, line_spacing=1.4)

with Printer.open() as p:
    p.text("お知らせ", style=HEADING)
    p.text("本日は臨時休業とさせていただきます。", style=BODY)
```

#### 1 行に入る文字数

印字幅 576 ドットでの実測値。半角は比例フォントなので目安（`A` 基準）。

| `font_size` | 全角 | 半角 | 用途の目安 |
| --- | --- | --- | --- |
| 16 | 36 | 48 | 註釈・但し書き |
| 20 | 28 | 38 | 副見出し・日付 |
| **24** | **24** | **32** | **本文（既定）** |
| 32 | 18 | 24 | 小見出し |
| 48 | 12 | 16 | 見出し |
| 72 | 8 | 10 | 大見出し |

印字せずに行数だけ知りたいときは `measure()` を使う。

```python
from itpp068.text import measure

print(measure("長い文章…", style=TextStyle(font_size=20)))  # -> 3
```

### フォントを変える

既定は macOS 標準のヒラギノ角ゴシック（通常 W3 / 太字 W6）。変える方法は 3 つある。

**1. 呼び出しごとに指定する** — 一番細かく制御できる。

```python
MINCHO = "/System/Library/Fonts/ヒラギノ明朝 ProN.ttc"

with Printer.open() as p:
    p.text("角ゴシック（既定）")
    p.text("明朝体で印字", font=MINCHO)
    p.text("TTC のフェイスを選ぶ", font="/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc:2")
```

`TextStyle` にも同じものを持たせられる。文字列やパスからは `font_spec()` で変換する。

```python
from itpp068 import TextStyle, font_spec

MINCHO_HEADING = TextStyle(font_size=40, align="center", font=font_spec(MINCHO))
```

**2. 環境変数で既定を差し替える** — プロセス全体に効く。CLI からも使える。

```bash
export ITPP068_FONT="/path/to/NotoSansJP-Regular.ttf"
export ITPP068_FONT_BOLD="/path/to/NotoSansJP-Bold.ttf"
export ITPP068_FONT="/path/to/font.ttc:2"   # TTC のフェイス番号は末尾に付ける
```

**3. 候補リストを書き換える** — アプリ側で恒久的に既定を変えたいとき。

```python
from pathlib import Path
from itpp068 import fonts

fonts.REGULAR_CANDIDATES = (fonts.FontSpec(Path("/path/to/Regular.otf")),)
fonts.BOLD_CANDIDATES = (fonts.FontSpec(Path("/path/to/Bold.otf")),)
fonts.resolve_font.cache_clear()   # 解決結果はキャッシュされるので忘れずに
```

#### 使えるフォントを調べる

```bash
itpp068 devices        # 末尾に「利用できる日本語フォント」が出る
```

```python
from itpp068 import available_fonts, resolve_font

print(resolve_font())            # 実際に使われるフォント
print(available_fonts())         # 候補のうち実在するもの
```

#### フォント選びの勘どころ

感熱紙は 203dpi で、細い線は飛びやすく太い線は潰れやすい。

- **本文にはゴシック体（サンセリフ）**が向く。明朝体はハネや払いが 24px では潰れる
- **かすれるなら太字か重いウェイト**へ。`bold=True` か、W3 の代わりに W4/W5 を既定にする
- **潰れるなら軽いウェイト**へ。W0〜W2 も入っている
- TTC は書体の詰め合わせ。`itpp068 devices` に出る `index=` がフェイス番号

### 画像を印字する

#### 読み込ませ方

`Printer.image()` は **ファイルパスでも Pillow の画像オブジェクトでも**受け取る。

```python
from io import BytesIO
from pathlib import Path

from PIL import Image

with Printer.open() as p:
    p.image("logo.png")                       # パス（文字列）
    p.image(Path("assets") / "logo.png")      # pathlib.Path
    p.image(Image.open("photo.jpg"))          # Pillow の画像
    p.image(Image.open(BytesIO(data)))        # メモリ上のバイト列から
```

形式は Pillow が読めるもの（PNG / JPEG / GIF / BMP / TIFF / WebP など）。
**SVG は読めない**ので、先に PNG へラスタライズしておく。

#### 二値化の方式を選ぶ

プリンタは白か黒しか打てない。中間調をどう表現するかを `dither` で選ぶ。

| 指定 | 方式 | 向いている画像 |
| --- | --- | --- |
| `"atkinson"`（既定） | 誤差の 6/8 だけ拡散し、残りは捨てる | 写真全般。コントラストが立ち、細部が読める |
| `"floyd-steinberg"` | 誤差拡散の定番 | 階調を忠実に出したいとき |
| `"bayer"` | 組織的ディザ（規則的な網点） | 平坦な面が多い図版、網点の見た目を揃えたいとき |
| `"none"` | しきい値による単純二値化 | ロゴ、線画、文字、アイコン |

```python
p.image("photo.jpg")                            # 既定の atkinson
p.image("photo.jpg", dither="floyd-steinberg")
p.image("logo.png", dither="none")              # ロゴ → 単純二値化
p.image("faint.png", dither="none", threshold=180)  # 薄い線も拾う
```

`True` / `False` も引き続き使える（それぞれ `floyd-steinberg` / `none`）。

`threshold`（既定 128）は `"none"` のときだけ効く。値を上げるほど多くの画素が
黒になる。**薄いロゴが消えるなら上げ、潰れるなら下げる。**

#### 暗く潰れるときはガンマを上げる

サーマルヘッドはドットが隣へ滲むため、原画より暗く出る。`gamma` で中間調を
持ち上げると印字結果が原画に近づく。

```python
p.image("photo.jpg", gamma=1.8, sharpen=0.8)  # 実機で選んだ写真向けの設定
p.image("photo.jpg", gamma=2.2)               # さらに明るく
```

`Printer.image` は素の部品なので、既定では階調をいじらない（`gamma=1.0`）。
`itpp068 print photo.jpg` や `itpp068.print_file()` で刷る場合は、上の写真向けの
設定が自動で使われる。

| 引数 | 既定 | 説明 |
| --- | --- | --- |
| `gamma` | `1.0` | 1 より大きいほど明るい。写真なら 1.8 前後 |
| `sharpen` | `0.0` | アンシャープマスクの強さ。縮小で甘くなった輪郭を締める |

> **Atkinson はコントラストを強める方式であって「明るくする」方式ではない。**
> 誤差の 2/8 を捨てるため、明部はより白く、暗部はより黒くなる（実測: 階調 200 の
> 平坦面は理論値 0.216 に対し黒画素 0.148、階調 32 の面は完全な黒）。
> 全体を明るくしたいときは `gamma` を使う。

#### 大きさと配置

```python
p.image("logo.png", align="center")           # 既定は center
p.image("logo.png", align="left")
p.image("banner.png", max_width=400)          # 400 ドット幅に縮小
p.image("logo.png", invert=True)              # 白黒反転
```

- 印字幅（既定 576 ドット）**より広い画像は縦横比を保って自動で縮小**される
- 狭い画像は拡大されない。大きく出したいなら呼び出し側でリサイズする
- 揃え位置は印字幅いっぱいのキャンバスにホスト側で配置して決めるので、プリンタの
  設定に依存しない

**203dpi なので 8 ドット ≒ 1mm。** 幅 40mm のロゴなら 320 ドットで用意する。

```python
from PIL import Image

logo = Image.open("logo.png")
logo = logo.resize((320, round(logo.height * 320 / logo.width)), Image.Resampling.LANCZOS)
p.image(logo, dither=False)
```

#### 透過 PNG

透明部分は**白**（＝印字しない）として扱う。ロゴの背景が黒く潰れることはない。

#### 印字前に結果を確認する

二値化の結果は実際に印字するまで分かりにくい。`preview` で確かめる。

```bash
itpp068 preview image logo.png -o check.png              # 誤差拡散
itpp068 preview image logo.png --no-dither -o check.png  # 単純二値化
```

```python
from itpp068.raster import prepare_image

prepare_image("logo.png", dither=False, threshold=160).save("check.png")
```

### PDF を印字する

`[pdf]` の extras が必要（[インストール](#インストール)の 4 で `pip install -e '.[pdf]'`
としていれば入っている）。

```python
with Printer.open() as p:
    p.pdf("report.pdf")                              # 全ページ
    p.pdf("report.pdf", pages="1-3,5")               # ページ指定（文字列）
    p.pdf("report.pdf", pages=[1, 3])                # ページ指定（番号）
    p.pdf("slides.pdf", rotation=90)                 # 横長資料を回して大きく
    p.pdf("paper.pdf", photo_gamma=2.2)              # 写真をもっと明るく
    p.pdf("scan.pdf", dither="atkinson")             # ページ全体を同じ方式で
    p.pdf("faint.pdf", threshold=210)                # 文字が薄いとき
    p.pdf("secret.pdf", password="...")              # 暗号化された PDF
    p.pdf("report.pdf", page_gap_dots=0)             # ページ間の余白をなくす
    p.pdf("report.pdf", trim=False)                  # ページ余白を残す
    p.pdf("report.pdf", margin_dots=16)              # 左右に 2mm 残す
    p.cut()
```

| 引数 | 既定 | 説明 |
| --- | --- | --- |
| `pages` | `None`（全ページ）| `[1, 3]` か `"1-3,5"` |
| `dither` | `None`（領域別）| 指定するとページ全体をその方式で処理する |
| `threshold` | `190` | 文字部分のしきい値。文字が消えるなら上げる |
| `photo_dither` | `"atkinson"` | 埋め込み画像の二値化方式 |
| `photo_gamma` | `1.8` | 埋め込み画像のガンマ |
| `photo_sharpen` | `0.8` | 埋め込み画像の輪郭強調 |
| `supersample` | `2` | 内部描画の倍率。大きいほど綺麗だが遅い |
| `rotation` | `0` | 0 / 90 / 180 / 270 |
| `page_gap_dots` | `24` | ページ間の余白 |
| `trim` | `True` | ページ余白を切り詰めて紙幅いっぱいに広げる |
| `margin_dots` | `0` | 切り詰めたあとに残す余白 |
| `password` | `None` | 暗号化された PDF のパスワード |

ページ数を先に知りたいときや、画像として取り出したいときは `itpp068.pdf` を直接使う。

```python
from itpp068 import pdf

print(pdf.page_count("report.pdf"))
for page in pdf.render_pages("report.pdf", width=576, pages=[1, 2]):
    page.save(...)          # モード "L" の Pillow 画像
```

### QRとバーコードを印字する

これらはプリンタ側がシンボルを生成する。画像化しないので高速で読み取り精度も高い。

```python
with Printer.open() as p:
    p.qr("https://example.com/日本語も可")          # 既定 size=8, 誤り訂正 M
    p.qr("重要な情報", size=10, error_correction="H")
    p.barcode("491234567890", kind="jan13")        # チェックディジットは自動計算
    p.barcode("ITEM-0001", kind="code128", height=100, hri="below")
    p.pdf417("PDF417 のデータ")
```

| 種別 | `kind` | データの制約 |
| --- | --- | --- |
| JAN13 / EAN13 | `jan13` `ean13` | 12 桁（チェックディジット自動計算）or 13 桁 |
| JAN8 / EAN8 | `jan8` `ean8` | 7 桁 or 8 桁 |
| UPC-A / UPC-E | `upca` `upce` | 11 or 12 桁 / 6,7,8,11,12 桁 |
| CODE39 | `code39` | `0-9 A-Z SP $ % + - . /` |
| CODE128 | `code128` | ASCII（コードセット `{B` を自動で補う） |
| CODE93 / ITF / CODABAR | `code93` `itf` `codabar` | ASCII / 偶数桁の数字 / `A`〜`D` で始まり終わる |

QR は既定で UTF-8 として埋め込むので、日本語もそのまま渡せる。読み取れないときは
`size` を大きく（8 以上）、`error_correction="H"` にする。

### 紙送りとカット

```python
p.rule()                       # 太さ 2 ドットの横線
p.rule(thickness=1, margin=40) # 細い線を左右 40 ドット空けて
p.feed(3)                      # 3 行ぶん紙送り
p.feed_dots(16)                # 16 ドット（約 2mm）の余白
p.cut()                        # パーシャルカット（既定で 40 ドット送ってから切る）
p.cut("full")                  # フルカット
p.cash_drawer()                # キャッシュドロアを開く
```

`with` を抜けるときに送信内容をフラッシュして接続を閉じるが、**紙送りやカットは自動では
行わない**（意図しない紙の消費を避けるため）。`p.cut()` を明示的に呼ぶ。

### ステータスを調べる

```python
with Printer.open() as p:
    state = p.status()
    print(state.describe())     # -> 印字可能
    if not state.ready:
        print(state.problems()) # -> ['カバーが開いています']
    print(state.paper_near_end, state.cover_open, state.raw)
```

USB 接続時のみ。CUPS の raw キュー経由は片方向なので `NotBidirectionalError` になる。

## 細かいデザインをする

`Printer.text` は「1 行 1 スタイルで、幅いっぱいに流し込む」ことしかしない。
それより凝ったレイアウト（1 行の中で左右に振り分ける、枠で囲む、表を組む、文字と図を
重ねる）は、**Pillow で自分で 1 枚の画像を組み、`Printer.image` で送る**。
これが本ライブラリでの基本形になる。

### なぜ空白での桁揃えではだめか

日本語フォントは比例フォントで、半角スペースの幅（24px 指定で約 8px）は英数字の幅
（約 16〜18px）と一致しない。空白を詰めても右端は揃わない。

### 例 1: 左右に振り分けた明細行

```python
from PIL import Image, ImageDraw

from itpp068 import Printer
from itpp068.fonts import load_font
from itpp068.raster import PRINT_WIDTH_DOTS


def row(left, right, *, width=PRINT_WIDTH_DOTS, font_size=24, bold=False):
    """左端と右端に文字を置いた 1 行ぶんの画像を作る。"""
    font = load_font(font_size, bold=bold)
    ascent, descent = font.getmetrics()
    height = round((ascent + descent) * 1.25)

    # 左が長すぎて金額とぶつかるときは、左を省略記号で詰める
    available = width - font.getlength(right) - font.getlength("  ")
    if font.getlength(left) > available:
        while left and font.getlength(left + "…") > available:
            left = left[:-1]
        left += "…"

    image = Image.new("L", (width, height), 255)
    draw = ImageDraw.Draw(image)
    y = (height - (ascent + descent)) // 2
    draw.text((0, y), left, font=font, fill=0, anchor="la")       # 左寄せ
    draw.text((width, y), right, font=font, fill=0, anchor="ra")  # 右寄せ
    return image


with Printer.open() as p:
    p.image(row("ブレンドコーヒー x2", "￥960"))
    p.image(row("チーズケーキ x1", "￥620"))
    p.rule(thickness=1)
    p.image(row("合計", "￥1,738", font_size=40, bold=True))
    p.feed(3)
    p.cut()
```

動く全体像は [examples/receipt.py](examples/receipt.py) にある。リポジトリのルートで、
`(.venv)` の付いたターミナルから実行する。

```bash
python examples/receipt.py --preview   # 紙を使わず確認
python examples/receipt.py             # 印字する
```

### 例 2: 枠で囲んだクーポン

`ImageDraw` が使えるので、線・矩形・円・多角形は何でも描ける。

```python
from PIL import Image, ImageDraw

from itpp068.fonts import load_font
from itpp068.raster import PRINT_WIDTH_DOTS as W


def coupon(title, code):
    image = Image.new("L", (W, 180), 255)
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((8, 8, W - 9, 171), radius=16, outline=0, width=4)
    # 切り取り線
    for x in range(24, W - 24, 16):
        draw.line((x, 96, x + 8, 96), fill=0, width=2)

    draw.text((W // 2, 50), title, font=load_font(32, bold=True), fill=0, anchor="mm")
    draw.text((W // 2, 136), code, font=load_font(28), fill=0, anchor="mm")
    return image


p.image(coupon("ドリンク 100 円引き", "CODE: ABC-123"), dither=False)
```

`anchor` は Pillow のアンカー指定。`"la"` = 左・アセンダ、`"mm"` = 中央・中央、
`"ra"` = 右・アセンダ。

### 例 3: 既存の組版結果を素材として使う

`render_text()` は `Printer.text` と同じ組版を行って画像を返すだけなので、
折り返しや禁則処理の恩恵を受けたまま、自分のキャンバスへ貼り込める。

```python
from PIL import Image

from itpp068 import TextStyle, render_text
from itpp068.raster import PRINT_WIDTH_DOTS as W

body = render_text("長い本文…", width=W - 80, style=TextStyle(font_size=20))

canvas = Image.new("L", (W, body.height + 24), 255)
canvas.paste(body, (40, 12))            # 左右に 40 ドットの余白を作る
p.image(canvas, dither=False)
```

> **組んだ画像を送るときは `dither=False`。**
> 文字や線に誤差拡散をかけると輪郭が点々に崩れる。誤差拡散は写真だけに使う。

### 送信内容を確かめる

紙を使わずに、実際に送られるバイト列を検査できる。

```python
from itpp068 import FakeTransport, Printer

fake = FakeTransport()
p = Printer(fake)
p.text("テスト").rule().qr("https://example.com").cut()

print(len(fake.data), "バイト")
print(fake.data[:16].hex(" "))
```

ラスタの総行数から紙の消費量も見積もれる（203dpi なので `行数 / 203 * 25.4` mm）。

## 設計上の判断

以下は要点だけを示す。判断に至った経緯・検討した代替案・影響は
[docs/decisions/](docs/decisions/)（ADR）に残してある。

### 日本語は画像として送る

本機は GB18030（中国語）系の 2 バイト文字しか持たないため、日本語の漢字をテキスト
モードで送ると化ける。そこで Pillow で 576 ドット幅のビットマップへ組版し、
`GS v 0`（ラスタビットイメージ）で送っている。任意の字形・任意のレイアウトが確実に
出る代わりに、テキストモードより送信バイト数は増える。

### 揃え位置はホスト側で決める

テキストと画像は印字幅いっぱいのキャンバスに配置してからラスタ化するため、揃え位置が
プリンタの `ESC a` の実装に依存しない。QR・バーコードはプリンタがシンボルを生成する
ため、こちらは `ESC a` を使う。

### 禁則処理は「ぶら下げ」ではなく「追い出し」

行末へ押し込むぶら下げは印字幅を超えうる。超えた行はラスタ化の際に無言で切り落とされて
文字が消えるため採用せず、前行の末尾を次行へ送る追い出しで解消する。

### PDF の描画には pypdfium2 を使う

`pypdfium2` は Chrome の PDF エンジン（PDFium）のラッパーで、BSD-3-Clause /
Apache-2.0 かつ外部バイナリの導入を必要としない自己完結した wheel が配布されている。
`PyMuPDF` は AGPL のため、本プロジェクトのライセンスを縛らないよう採用していない。
`pdf2image` は poppler の別途導入が要る。

PDF は必須依存にせず `[pdf]` の extras に置いた。PDF を刷らない用途では
`Pillow` と `pyusb` だけで動く。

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
| `command not found: itpp068` | 仮想環境が有効になっていない。リポジトリへ `cd` して `source .venv/bin/activate`（[詳細](#ターミナルを開き直したら毎回-activate-する)）。プロンプトに `(.venv)` が付いていれば有効 |
| `ModuleNotFoundError: No module named 'itpp068'` | 同上。Python ファイルも `(.venv)` の付いたターミナルから `python hello.py` で実行する |
| `(.venv)` は付いているのに `command not found` | インストールが済んでいない。`pip install -e '.[pdf]'` を実行する |
| `PDF の印字には pypdfium2 が必要です` | extras 抜きで入れている。`pip install -e '.[pdf]'` で入れ直す |
| `USB プリンタが見つかりません` | 電源とケーブルを確認し、`itpp068 devices` で認識状況を見る |
| `USB インタフェースを確保できません` | CUPS のジョブが実行中でないか確認する。`lpstat -o` で確認し、`cancel -a` で消す |
| 印字が薄い / かすれる | DIP スイッチ SW-3 で印字濃度を DARK にする。`bold=True` か重いウェイトのフォントも有効 |
| 細い線が消える | 線を 2 ドット以上にする。画像は `dither=False` にして `threshold` を上げる |
| 写真が真っ黒に潰れる | `dither=True`（既定）にする。単純二値化では中間調が表現できない |
| PDF の文字が消える / 薄い | `--threshold` を上げる（既定 190、`210` 前後まで）。`--rotate 90` で拡大するのも有効 |
| PDF の文字が潰れる | `--threshold` を下げる |
| PDF 内の写真が真っ黒に潰れる | 既定で領域別に処理されるので通常は起きない。`--dither none` を明示していないか確認する。なお `--rotate` 指定時は領域別が効かない |
| 写真が暗すぎる / 明るすぎる | `--photo-gamma` を上下させる（PDF）、`gamma=` を上下させる（画像）|
| PDF が小さすぎて読めない | 既定でページ余白は切り詰めている。横長なら `--rotate 90`。それでも小さいなら必要なページだけ刷る |
| 端の文字が切れる | `--margin 16` で余白を少し残す |
| ロゴの背景が黒くなる | 透過 PNG は白として扱われる。背景が白でない画像は `invert` や `threshold` を見直す |
| 右端が切れる | `--width 384`（58mm 設定）を試す。DIP スイッチ SW-3 の 58mm 設定と合っているか確認する |
| 日本語が四角（豆腐）になる | `itpp068 devices` でフォントが検出されているか確認し、無ければ `ITPP068_FONT` を設定する |
| 金額などの桁が揃わない | 空白での桁揃えは比例フォントでは効かない。[細かいデザインをする](#細かいデザインをする) を参照 |
| QR が読み取れない | `--size` を大きくする（8 以上を推奨）、`--ec H` で誤り訂正を上げる |
| カッターが動かない | DIP スイッチ SW-1 でカッターが有効になっているか確認する |
| プリンタが応答しなくなった | 電源を切り、FEED ボタンを押しながら電源を入れて 20 秒でリセット |

## 開発

開発ツールは `[dev]` の extras に入っている。

```bash
source .venv/bin/activate
pip install -e '.[dev]'
```

```bash
pytest              # 実機不要のテスト
pytest -m hardware  # 実機を使うテスト（1 つだけ感熱紙を消費する）
ruff check .
mypy src
```

コマンドの詳細は [docs/escpos-reference.md](docs/escpos-reference.md) を参照。

ブランチ・コミット・PR の進め方は [CONTRIBUTING.md](CONTRIBUTING.md) にまとめてある。

## ライセンス

MIT
