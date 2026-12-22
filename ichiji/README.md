# 一次情報コレクター（ichiji）

> **Google Antigravity で動かす場合は [ANTIGRAVITY.md](ANTIGRAVITY.md)（移行仕様書）を Antigravity に渡してください。**ブラウザ収集・エージェントによる見直し・困ったときの Claude 相談・Google ドライブ連携もそこにまとめています。

政府機関・企業発表・適時開示（決算短信など）から**発表元の情報を直接**集め、6つの分類に振り分けて定期更新するエージェントです。ニュースサイトの記事（二次情報）は対象外です。

```
RSS・HTML取得（GitHub Actions 毎時）→ 除外語で選別 → キーワード規則で6分類＋重要判定 →（任意）APIまたはAntigravityが残りを判定 → 分類別に蓄積
```

## 見る場所

| ファイル | 中身 |
|---|---|
| [digest.md](digest.md) | **まずここを見る。**分類ごとの「⭐重要」と「最新15件」。スマホのGitHubアプリでそのまま読める |
| `data/<分類>.json` | 分類ごとの蓄積（新しい順）。他のツール・クイズBotから読む用 |
| `latest.json` | 直近1回の実行結果（情報源ごとの成否、今回の新着） |
| [search/index.html](search/index.html) | 一次情報センター（検索・出典付き質問・Antigravity への指示・相談の回答・状態確認。アプリとしてインストール可）の原本。[ANTIGRAVITY.md](ANTIGRAVITY.md) §14 |
| [CLOUD_WORKER.md](CLOUD_WORKER.md) | PC が寝ていても動く部分（GitHub Actions とクラウド連携係）と、PC を自動で起こす設定 |

## 6つの分類

| キー | 分類 | 主な中身 | 更新間隔 |
|---|---|---|---|
| `policy` | 政策・法令 | 法律の成立・改正・施行、閣議決定、パブコメ、税制、補助金 | 3時間 |
| `product` | 新商品・サービス | 新発売、リニューアル、販売開始、提供開始 | 3時間 |
| `corporate` | 企業情報（決算・IR） | 決算短信、業績修正、配当、M&A、TOB、役員人事、不祥事開示 | 毎時 |
| `stats` | 統計・経済指標 | 物価、雇用、GDP、金融政策、各種調査結果、白書 | 6時間 |
| `safety` | 安全・リスク・行政処分 | リコール・自主回収、食中毒、鳥インフル・豚熱、重大製品事故、措置命令 | 毎時 |
| `trend` | ファッション・流行 | 流行色、着こなし、トレンドの予測・大賞、流行語、ヒット番付、今年の一皿 | 6時間 |

- 分類は**見出しの中身で決まります**（情報源ではなく）。例: TDnetの「新商品発売のお知らせ」は企業情報ではなく新商品へ、農水省の「鳥インフルエンザ疑似患畜」は安全へ
- どの分類のキーワードにも当たらない見出しは、情報源の既定分類に入ります（`decided_by: "fallback"`）
- **⭐重要**: 「成立・施行・閣議決定・業績予想の修正・公開買付・自主回収・措置命令」など影響が大きい語が見出しにあるもの

## 情報源（2026-12-05時点で配信を確認済み）

| 種別 | 情報源 |
|---|---|
| 政府 | 首相官邸、e-Govパブリックコメント、デジタル庁、経済産業省、国土交通省、総務省、厚生労働省、農林水産省、消費者庁、金融庁、財務省、日本銀行 |
| 決算・開示 | TDnet適時開示（東証。非公式の中継APIを利用、リンク先は各社の開示PDF） |
| 企業発表 | PR TIMES（件数が多いため分類キーワードに当たったものだけ） |
| 流行の調査・発表（2026-12-22 追加） | 日本流行色協会（JAFCA）、SHIBUYA109 lab.、ワールド、ジーユー（GU）、しまむら、きものやまと、オンワードホールディングス、Pinterest、LINEヤフー、メルカリ、楽天グループ、マイナビティーンズラボ、AMF（JC・JK流行語大賞）、LINEリサーチ、インテージ 知るギャラリー、クックパッド、ぐるなび。どれも発表した団体・企業自身の配信で、見出しの条件（`title_include`）に合うものだけ |

e-Stat 新着統計・食品安全委員会・公正取引委員会・日本流行色協会・オンワード・Pinterest は RSS が無いため、一覧ページから日付付きのリンクを拾います（`"type": "html"`）。予備のURL（`alt_urls`）を順に試し、拾えないときはページの写しを `ichiji/debug/` に残して、Antigravity がブラウザで補います。

## 変更のしかた（すべて `config.json`）

- **注目企業を追加**: `sources` の「（例）注目企業のニュースルーム」行を複製し、`url` を差し替えて `"enabled": false` を消す。PR TIMESの企業別RSSは `https://prtimes.jp/companyrdf.php?company_id=番号`
- **見出しで絞る**: 情報源に `title_include`（正規表現）を書くと、見出しが合う記事だけを採り、分類は `default_category` に固定する。告知の多い配信から、流行の調査だけを拾うときに使う
- **分類のキーワード**: `categories.<分類>.keywords`（分類用）と `important_keywords`（⭐判定用）
- **更新間隔**: `categories.<分類>.every_hours`
- **ノイズを減らす**: `exclude_keywords`（入札・採用情報などを除外済み）
- **保存量**: `retention_days`（既定90日、企業情報は30日、流行は365日）と `max_items_per_category`

変更後は手元で確認できます（書き込みなし）:

```bash
python ichiji/collect.py --force --dry-run
```

```bash
python -m unittest discover -s ichiji -p "test_*.py"
```

## API による補助分類（使わない・既定オフ）

Claude Pro・Google AI Pro の範囲に収めるため、この運用では有効にしません（API は従量課金で別請求）。仕組みだけ残しています。

キーワードで決まらなかった見出しだけを API に送り、分類と重要度を判定させます。「どれにも当たらない」と判定されたものは捨てます。Antigravity のエージェントが毎日見直す運用なら不要です。

- 有効化: リポジトリの Settings → Secrets and variables → Actions → **Variables** に `ICHIJI_LLM` = `1`
- 使うAPI: `ICHIJI_LLM_PROVIDER` = `gemini`（Secrets に `GEMINI_API_KEY`、モデル `gemini-3.8-flash`）または `claude`（既存の `ANTHROPIC_API_KEY`、モデル `claude-haiku-5-5`）
- 送るのは**公開されている見出しと発表元名だけ**。1回最大60件。費用の試算は [ANTIGRAVITY.md](ANTIGRAVITY.md) §8

## 手動実行

GitHub → Actions → **ichiji-collect** → Run workflow。分類を1つ選ぶとその分類の情報源だけ取得します。

## 制約

- 取得は見出し・リンク・要約（RSSに含まれる範囲）まで。PDF本文（決算短信の数値など）は読みません
- GitHubの定時実行は数分〜数時間遅れることがあります
- 取得に失敗した情報源は `latest.json` の `sources` に `ok: false` で残り、次の回に再試行します。URLが変わった場合は `config.json` を直してください
