# コントリビューションガイド

このリポジトリは MUNBYN ITPP068 を macOS から使うためのライブラリ + CLI です。
不具合報告・改善提案・PR を歓迎します。

## 開発環境

```bash
git clone https://github.com/shinyaoguri/munbyn-itpp068-macos.git
cd munbyn-itpp068-macos
python3 -m venv .venv
source .venv/bin/activate
pip install -e '.[dev]'
```

ターミナルを開き直すたびに `source .venv/bin/activate` が必要です
(プロンプトに `(.venv)` が付いていれば有効)。

## 検証

PR を出す前に次の 3 つを通してください。CI (Python 3.12 / 3.13 / 3.14) でも同じものが回ります。

```bash
pytest          # 実機不要のテスト
ruff check .    # lint (line-length 100)
mypy src        # 型チェック (strict)
```

実機を使うテストは既定でスキップされます。手元に ITPP068 があるときだけ実行してください。
**感熱紙を実際に消費します。**

```bash
pytest -m hardware
```

## テストの方針

- 実装の PR にテストを含めてください
- 不具合修正は、まず失敗する再現テストを書いてから直します
- 正常系だけでなく、失敗系・境界値を最低ひとつ入れてください
- 印字経路のテストは `FakeTransport` を使い、送信バイト列を検査します
  (実機は要りません)。組版・ラスタ化は生成された画像の画素を検査します

## ブランチとコミット

- `main` が唯一の長命ブランチです。`main` から `<type>/<短い説明>` のブランチを切ります
- コミットは [Conventional Commits](https://www.conventionalcommits.org/ja/v1.0.0/):
  `<type>(<scope>): <要約>`。type は `feat` / `fix` / `docs` / `refactor` / `test` /
  `chore` / `ci` / `perf` / `build`
- **PR タイトルも同じ形式**にしてください。squash merge のため、PR タイトルが
  そのまま `main` のコミットメッセージになります。CI の `pr-policy` ジョブが検査します
- コードの識別子は英語、コメント・ドキュメント・コミット要約は日本語で構いません

## PR

PR テンプレートに沿って、目的・変更点・確認方法を書いてください。
実機で確認した内容は CI では再現できないため、PR 本文が唯一の記録になります。

## 設計判断の記録

インタフェースの変更、依存の追加、印字経路の方針変更など、後から「なぜこうなっているか」を
問われる変更は [`docs/decisions/`](docs/decisions/) に ADR を追加してください
(状態 / 文脈 / 決定 / 影響 の 4 節)。既存の決定を覆す場合は、元の ADR の状態を
「廃止」または「置換」に更新します。

## 不具合報告

[Issue テンプレート](https://github.com/shinyaoguri/munbyn-itpp068-macos/issues/new/choose)
から起票してください。印字結果に関わる症状は、印字物の写真か `itpp068 preview` の出力画像を
添えてもらえると助かります。プリンタの DIP スイッチ設定 (用紙幅・カッター・印字濃度) が
関わることも多いため、あわせて書いてください。

## ライセンス

コントリビューションは [MIT License](LICENSE) の下で受け入れられます。
