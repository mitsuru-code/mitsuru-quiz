# 一次情報コレクター（ichiji）移行仕様書 — Google Antigravity 版

この文書は、Google Antigravity のエージェントに渡すだけで ichiji を稼働させるための仕様書です。人が読んでも、エージェントが読んでも同じ手順で進められるように書いています。

- 作成日: 2026-12-05
- 対象: Google Antigravity 2.0（App または IDE）、Google AI Pro 加入アカウント
- 正本: このファイル。ルールとスキルの実体は `.agents/` にあります（§3）

---

## 0. 使い方（最初の1回）

1. Antigravity で、このリポジトリ（`mitsuru-quiz`）の**ルートフォルダ**をワークスペースとして開く。サブフォルダの `ichiji/` を開くと、ルールとスキルが読み込まれません
2. エージェントに次の文を送る

```
ichiji/ANTIGRAVITY.md を読んで、§5「エージェントが行うセットアップ」と §7「受け入れ試験」を上から順に実行してください。私の操作が必要な箇所（§5-B）では止まって、何をすればよいか教えてください。最後に §7 の結果を表で報告してください。
```

3. エージェントに言われた手作業（ブラウザの許可、定期タスクの登録）をする

---

## 1. 目的と範囲

政府機関・企業の発表元・適時開示から**一次情報**を集め、5つの分類に振り分けて蓄積します。

| キー | 分類 | 主な中身 |
|---|---|---|
| `policy` | 政策・法令 | 法律の成立・改正・施行、閣議決定、パブコメ、税制、補助金 |
| `product` | 新商品・サービス | 新発売、リニューアル、販売開始、提供開始 |
| `corporate` | 企業情報（決算・IR） | 決算短信、業績修正、配当、M&A、TOB、役員人事、不祥事開示 |
| `stats` | 統計・経済指標 | 物価、雇用、GDP、金融政策、各種調査結果、白書 |
| `safety` | 安全・リスク・行政処分 | リコール・自主回収、食中毒、鳥インフル・豚熱、重大製品事故、措置命令 |

**対象外**: ニュースサイト・まとめ記事・SNS（二次情報）、PDF本文の数値の読み取り、Tavily などの外部検索API。

---

## 2. 全体構成（役割分担）

```
┌─ GitHub Actions（毎時・PCの電源と無関係・無料）────────────────┐
│ RSSのある14の情報源を取得 → キーワード規則で5分類 → コミット      │
└────────────────────────────────────────────────┘
                 │ 同じリポジトリの ichiji/data/ に蓄積
┌─ Antigravity（1日1回の定期タスク・Google AI Pro の枠内）──────────┐
│ ① RSSの無いサイトをブラウザで巡回（統計局・食品安全委・公取委・注目企業）│
│ ② 取り込み（同じ規則で分類・重複排除）                              │
│ ③ 規則で分類できなかった記事をエージェントが判定して反映             │
│ ④ コミット・push → ⑤ ⭐重要を報告                                 │
└────────────────────────────────────────────────┘
```

- 定時のRSS取得は今まで通り GitHub Actions が担当します（PCを閉じていても止まらないため）
- Antigravity は「ブラウザで見る作業」と「判断が要る作業」だけを担当します
- GitHub Actions も止めて Antigravity だけで動かす方法は §9

### 情報源

| 方式 | 情報源 | 既定の分類 |
|---|---|---|
| RSS（Actions） | 首相官邸、e-Govパブコメ、デジタル庁、経済産業省、国土交通省、総務省、厚生労働省、農林水産省、金融庁 | policy |
| RSS（Actions） | 消費者庁 | safety |
| RSS（Actions） | 財務省、日本銀行 | stats |
| RSS（Actions） | TDnet適時開示（非公式の中継API経由。リンク先は各社の開示PDF） | corporate |
| RSS（Actions） | PR TIMES（分類キーワードに当たったものだけ） | product |
| ブラウザ（Antigravity） | 総務省統計局 `https://www.stat.go.jp/` | stats |
| ブラウザ（Antigravity） | 食品安全委員会 `https://www.fsc.go.jp/` | safety |
| ブラウザ（Antigravity） | 公正取引委員会 `https://www.jftc.go.jp/houdou/pressrelease/index.html` | safety |

既定の分類は「どのキーワードにも当たらなかったとき」の行き先です。実際の分類は見出しの中身で決まります（例: TDnetの「新商品発売のお知らせ」は product）。

---

## 3. ファイル構成

| パス | 役割 | 編集 |
|---|---|---|
| `ichiji/collect.py` | 収集・分類・取り込み・見直し反映のスクリプト（Python 3.10+、標準ライブラリのみ） | 仕様変更時のみ |
| `ichiji/config.json` | 集めたい情報の設定（分類のキーワード・注目キーワード・更新間隔・情報源） | **いつでも変更可**（§6） |
| `ichiji/settings-template.md` | ドライブの「集めたい情報.md」のひな形 | 書式を変えるとき |
| `ichiji/escalate.py` | Claude との相互連携（相談資料・回答確認・結果の書き戻し。§11） | 仕様変更時のみ |
| `ichiji/CLAUDE_SIDE.md` | Claude（サブ）側の手順書 | 連携方法の変更時 |
| `ichiji/search/index.html` | 一次情報サーチ（検索・質問ページ）の原本。claude.ai のアーティファクトとして公開済み（§14） | 画面の変更時 |
| `ichiji/test_collect.py` / `ichiji/test_escalate.py` | オフライン試験（合計18件） | 仕様変更時のみ |
| `ichiji/data/<分類>.json` | 分類ごとの蓄積 | 手で編集しない |
| `ichiji/digest.md` | スマホで読む要約（分類ごとの⭐重要と最新15件） | 自動生成 |
| `ichiji/latest.json` | 直近の実行結果（情報源ごとの成否） | 自動生成 |
| `ichiji/state.json` | 情報源ごとの最終取得時刻・既読ID | 手で編集しない |
| `ichiji/inbox/` | ブラウザ収集・見直し・相談資料の作業ファイル（gitの対象外） | 作業用 |
| `.agents/rules/ichiji.md` | Antigravity のルール（作業の約束事） | 運用方針の変更時 |
| `.agents/skills/ichiji-collect/SKILL.md` | スキル: RSS収集＋見直し＋コミット | 手順の変更時 |
| `.agents/skills/ichiji-browser/SKILL.md` | スキル: ブラウザ収集＋取り込み（続けて ichiji-collect の後半） | 手順の変更時 |
| `.agents/skills/ichiji-escalate/SKILL.md` | スキル: Claude との相互連携（連携チェック・相談・指示の処理。§11） | 手順の変更時 |
| `.github/workflows/ichiji-collect.yml` | GitHub Actions の毎時実行 | §9 で止める場合のみ |

---

## 4. データ仕様

### 4-1. 記事レコード（`ichiji/data/<分類>.json` の `items[]`）

| 項目 | 内容 |
|---|---|
| `id` | `情報源キー-URLのSHA1先頭16桁`。重複排除のキー |
| `title` / `link` / `summary` | 見出し / 個別ページのURL（utm等は除去）/ 要約（RSSにあれば。200字まで） |
| `published` | 発表日時（JST、ISO 8601）。不明なら null |
| `source` / `source_kind` | 情報源名 / 政府・決算開示・企業発表・企業HP |
| `category` | 5分類のキー |
| `matched_keywords` | 分類に効いたキーワード |
| `important` / `important_reasons` | ⭐重要かどうか / 理由（当たった語、「エージェント判定」「LLM判定」） |
| `decided_by` | `rule`（キーワード）/ `fallback`（既定分類。見直し対象）/ `agent`（エージェントが見直し済み）/ `llm:gemini`・`llm:claude`（API判定） |
| `collected_at` | 取り込んだ日時 |

### 4-2. ブラウザ収集の取り込み形式（`--import`）

```json
[{"source_key": "stat", "title": "見出し", "link": "https://...", "published": "2026-12-05", "summary": ""}]
```
- `source_key` は `config.json` の `sources[].key`。無いキー・空の見出し・http(s)以外のリンクは警告を出して飛ばす
- 同じ記事（同じ情報源・同じURL）は何度取り込んでも1件

### 4-3. 見直しの入出力（`--review` / `--apply-review`）

- `--review` は、直近14日に取り込んだ `decided_by: fallback` の記事を JSON で標準出力に出す
- `--apply-review` に渡す形式:
```json
[{"id": "記事のid", "category": "policy|product|corporate|stats|safety|other", "important": false}]
```
- `other` は保存から外す。反映した記事は `decided_by: agent` になり、次回の見直し対象から外れる

### 4-4. 保存と間引き

- 保存期間 90日（企業情報は30日）、分類ごとの上限 500件（企業情報は1500件）
- 既読IDは別に8000件保持し、間引いた記事を新着と誤認しない

---

## 5. セットアップ

### 5-A. エージェントが行うセットアップ

1. 前提を確認する: `python3 --version`（3.10以上）、`git status`（ルートが `mitsuru-quiz`）、`git remote -v`（GitHubにpushできる認証があること。`git push --dry-run` で確認）
2. `.agents/rules/ichiji.md` と `.agents/skills/` の2つのスキルが読み込まれていることを確認する（Customizations の一覧に出る）
3. 作業フォルダを用意する: `mkdir -p ichiji/inbox`（`.gitignore` 済み）
4. 試験を実行する: `python -m unittest discover -s ichiji -p "test_*.py"` → 18件合格
5. 書き込みなしで実際に取得してみる: `python ichiji/collect.py --force --dry-run` → 失敗した情報源があれば名前を控える
6. §5-B をユーザーに案内し、完了を待つ
7. §7 の受け入れ試験を実行する

### 5-B. ユーザーが手で行う操作

**(1) ブラウザの準備** — どちらか一方

- **Antigravity App（個人アカウント）**: 内蔵ブラウザが使われるので準備不要
- **Antigravity IDE で Chrome を使う場合**: Chrome 144以上を起動 → アドレス欄に `chrome://inspect/#remote-debugging` → 「Allow remote debugging for this browser instance」をオン。エージェントが接続するときに Chrome が許可を求めるので60秒以内に Allow。IDE側に Node.js が必要（`npx` を使うため）

**(2) ブラウザの許可サイト** — Settings → Browser → Browser Subagent → Browser Actuation Rules → Execute URLs に次の3つを追加（確認なしで開けるようにする）

```
www.stat.go.jp
www.fsc.go.jp
www.jftc.go.jp
```

**(3) 定期タスクの登録** — Antigravity App の Scheduled Tasks パネル（またはエージェントとの会話で `/schedule`）

| 項目 | 値 |
|---|---|
| プロジェクト | mitsuru-quiz |
| スケジュール | `CRON_TZ=Asia/Tokyo 13 7 * * *`（毎朝7:13。正時は混むので13分） |
| プロンプト | 下の文 |

```
mitsuru-quiz リポジトリで一次情報の定期収集を行う。ichiji/ANTIGRAVITY.md の §6「毎日の流れ」に従い、まず連携チェック（スキル ichiji-escalate の A）で Claude からの回答・指示を処理し、続けてスキル ichiji-browser を実行する（ブラウザ収集→取り込み→見直し→コミット→報告）。ブラウザが使えない場合はスキル ichiji-collect だけを実行し、その旨を報告に書く。Tavily などの検索APIは使わない。最後に、今回増えた⭐重要の見出しとリンク、失敗した情報源を日本語で報告する。
```

- 定期タスクは **PCで Antigravity が起動している間だけ**動きます。PCを閉じている日は、RSS分だけ（GitHub Actions）が更新されます
- 夕方も回したい場合は、同じプロンプトで `CRON_TZ=Asia/Tokyo 47 16 * * 1-5`（平日16:47）を追加

---

## 6. 運用

### 毎日の流れ（定期タスク）

1. `git pull --rebase` → 連携チェック（スキル `ichiji-escalate` の A。Claude からの回答・指示を処理）
2. スキル `ichiji-browser`: ブラウザ型の情報源を巡回 → `ichiji/inbox/browser.json` → `--import`
3. スキル `ichiji-collect` の手順3〜7: `--review` → エージェントが判定 → `--apply-review` → コミット・push → 報告

### push が失敗したとき

GitHub Actions も毎時 `ichiji/` にコミットするため、まれに push が拒否されます。

1. `git status` で、`ichiji/` 以外に未コミットの変更が**無い**ことを確かめる。ある場合は以下を行わず、ユーザーに報告して止まる
2. 次を順に実行する（`ichiji/inbox/` は git の対象外なので消えません）
```bash
git rebase --abort 2>/dev/null; git fetch origin
git reset --hard origin/main
python ichiji/collect.py --import ichiji/inbox/browser.json
python ichiji/collect.py --apply-review ichiji/inbox/review.json
git add ichiji/ && git commit -m "ichiji: 一次情報を更新（Antigravity）" && git push
```
3. force push はしない。2回続けて失敗したら報告して止まる

### 集めたい情報を変える（いつでも可）

設定はすべて `ichiji/config.json` に集まっています。変更の入口は3つで、どれを使っても Antigravity が反映し、`--validate`（書き間違いの検査）と試験を通してからコミットします。

| 入口 | やり方 | 反映のタイミング |
|---|---|---|
| ① ドライブの「集めたい情報」 | ドライブの `連携/設定/集めたい情報.md` を書き換える（スマホ可）。見出しは「注目キーワード／追加したい情報源／外したい情報源／集めたくない話題／分類の調整／更新の頻度」 | 次の定期実行（急ぎなら Antigravity に「設定を反映して」） |
| ② Claude に頼む | claude.ai で「ichiji の注目キーワードに○○を足して」→ Claude が ①のファイルを書き換えるか、`連携/指示/` に指示を置く | 次の定期実行 |
| ③ Antigravity に直接頼む | 「○○の発表も集めて」「△△は外して」 | その場で |

- 注目キーワード（`watch_keywords`）に書いた企業名・テーマを含む記事は、分類を問わず⭐重要になります（理由に「注目:○○」と付く）
- 情報源を外すときは削除せず `"enabled": false` にします（戻しやすくするため）
- 結果はドライブの `連携/結果/settings-日時-result.md` に届きます

### 情報源を増やす（config.json を直接直す場合）

- **RSSがある**: `config.json` の `sources` に1行追加（`key`・`name`・`kind`・`url`・`default_category`）。GitHub Actions が自動で取りに行く
- **RSSが無い**（企業のニュースページなど）: `"type": "browser"` と、どの欄を読むかを書いた `"how"` を付けて追加。ブラウザ収集の対象になる
- 追加後は `python ichiji/collect.py --force --dry-run` と試験で確認してからコミットする
- ⚠️ このリポジトリは**公開**です。`config.json` に書いた注目企業の一覧は誰でも見られます。取引先・競合の名前を伏せたい場合は、リポジトリを非公開にしてから追加してください（非公開にすると GitHub Actions に無料枠の上限がかかります。§8）

### 分類の精度を上げる

- 同じ誤りが2回出たら `config.json` のキーワードに反映する（`keywords` は分類用、`important_keywords` は⭐判定用、`exclude_keywords` は除外）
- 変更後は必ず `python -m unittest discover -s ichiji -p "test_*.py"` を通す。`test_collect.py` の見出しは分類の試験セットを兼ねています

---

## 7. 受け入れ試験

エージェントは次を順に実行し、結果を表で報告する。

| # | 確認内容 | 合格条件 |
|---|---|---|
| 1 | `python -m unittest discover -s ichiji -p "test_*.py"` | 18件すべて合格 |
| 2 | `python ichiji/collect.py --force --dry-run` | 情報源の成功が14件中12件以上。失敗した情報源の名前を報告 |
| 2b | `python ichiji/collect.py --validate` | 「問題なし」 |
| 3 | ルールとスキルの読み込み | Customizations にルール `ichiji` とスキル3つ（ichiji-collect / ichiji-browser / ichiji-escalate）が表示される |
| 4 | ブラウザ収集（スキル ichiji-browser を1回、手動で実行） | 3つのサイトから各1件以上を `browser.json` に書けた。無作為の3件で見出し・日付がページと一致 |
| 5 | 取り込み | `--import` で警告なし。新着が `ichiji/digest.md` に出る |
| 6 | 見直し | `review.json` の件数が `review-src.json` と一致し、`--apply-review` が完了 |
| 7 | コミット・push | GitHub上に「ichiji: 一次情報を更新（Antigravity）」のコミットが出る。`ichiji/` 以外の変更を含まない |
| 8b | 検索用データベース | `ICHIJI_DRIVE_DIR` を設定した状態で収集（#5）した後、ドライブの `連携/データベース/` に `一次情報DB-policy.txt` など5ファイルがあり、各行数が `ichiji/data/<分類>.json` の件数と一致。一次情報サーチ（§14）で記事が表示される |
| 8 | 連携（ドライブ） | `python ichiji/escalate.py --problem "受け入れ試験" --no-tests` で依頼がドライブの `連携/依頼/` に出る → Claude に「ichiji の連携フォルダの未回答の依頼に答えて」と頼み、`連携/回答/` に回答が出る → `--check` で「回答あり・未処理 1 件」→ `--result … --status 解決 --note "受け入れ試験"` で 0 件に戻る |
| 9 | 定期タスク | 登録後、翌朝7:13の実行結果が会話一覧に残り、#4〜#7と同じ結果になっている |

#9 は翌日にしか確認できません。定期タスクの中でブラウザが動かない場合は、プロンプトの指示どおり RSS の見直しだけが行われます。その場合は、ブラウザ収集を朝に手動で「スキル ichiji-browser を実行して」と頼む運用に切り替えます。

---

## 8. 費用（2026-12-05 時点）

| 項目 | 費用 | 根拠・注意 |
|---|---|---|
| GitHub Actions（毎時のRSS取得） | **0円** | リポジトリが公開のため標準ランナーは無料。非公開にした場合は無料枠（Freeプランで月2,000分）を、この処理だけで月720分ほど使う見込み（1回1分×毎時。既存の毎時処理もあるため要注意） |
| Antigravity（1日1回の定期タスク） | **追加0円** | Google AI Pro の枠内（5時間ごとに回復・週の上限あり。枠の数字は非公表）。毎時回すと枠を圧迫するので1日1〜2回を推奨 |
| Gemini API（任意。既定オフ） | 0円〜月1,000円程度 | Antigravity のエージェントが見直すなら不要。Actions 側でも自動判定したい場合だけ使う。下記 |

**Gemini API を使う場合**（GitHub Actions で規則外の見出しを自動判定）

- モデル: `gemini-3.8-flash`（固定）。料金は100万トークンあたり入力 $0.75・出力 $3.75、**2027-01-01から入力 $1.50**に値上げ（公式料金ページ）。出力の新料金はページで確認できず、同じく倍の $7.50 と仮定
- 無料枠あり（回数制限付き）。ただし無料枠では送った内容が Google のサービス改善に使われる場合があります（送るのは公開済みの見出しだけです）
- 試算（毎時・1回20見出し、入力1,500＋出力1,000トークン（思考を含む）×月720回 ≒ 入力110万・出力70万トークン）: 2027年以降の料金で **月 約$7（約1,000円）**
- 同じ試算で Claude Haiku 5.5 なら月 約$0.5（約70円）。Google AI Pro の加入は Gemini API の料金とは別請求です
- 有効化: GitHub の Settings → Secrets に `GEMINI_API_KEY`、Variables に `ICHIJI_LLM=1` と `ICHIJI_LLM_PROVIDER=gemini`

---

## 9. 完全移行（GitHub Actions も止める場合）

PCを常に起動しておける場合だけ選んでください。PCを閉じると収集が止まります。

1. GitHub → Actions → **ichiji-collect** → 右上の「…」→ Disable workflow
2. Antigravity の定期タスクを2本にする
   - RSS: `CRON_TZ=Asia/Tokyo 21 */3 * * *`（3時間ごと）、プロンプト「スキル ichiji-collect を実行し、報告する。」
   - ブラウザ: §5-B(3) のまま（毎朝7:13）
3. 企業情報・安全リスクは本来毎時ですが、AI Pro の枠を考えて3時間ごとにしています。足りなければ `config.json` の `every_hours` と定期タスクの間隔を合わせて調整

戻すときは、ワークフローを Enable にして RSS の定期タスクを削除します。

---

## 10. 戻し方

- Antigravity での運用をやめる: 定期タスクを削除する。GitHub Actions の RSS 収集はそのまま続く
- ichiji ごとやめる: Actions の ichiji-collect を Disable にし、`ichiji/`・`.agents/`・`.github/workflows/ichiji-collect.yml` を削除する
- 誤った取り込みを戻す: `git log -- ichiji/` で該当コミットを探し、`git revert <コミット>`
- Claude との連携だけやめる: 環境変数 `ICHIJI_DRIVE_DIR` を消す（相談資料はリポジトリ内の `ichiji/inbox/` にだけ作られ、貼り付けで相談する形に戻る）

---

## 11. Claude との相互連携（Google ドライブ経由）

**Antigravity がメイン、Claude がサブ**です。Antigravity が日々の収集・判定・修正を行い、行き詰まったときと、人が Claude 経由で指示したいときだけ Claude が加わります。受け渡しはすべて Google ドライブの連携フォルダで行います。

### 連携フォルダ（ドライブ: `一次情報コレクター（ichiji）/連携/`）

| フォルダ | ファイル | 書く側 → 読む側 | 中身 |
|---|---|---|---|
| `依頼/` | `escalation-日時.md` | Antigravity → Claude | 相談資料（問題・試したこと・エラー・状態・設定・関連ファイル・回答形式の指示） |
| `回答/` | `escalation-日時-answer.md` | Claude → Antigravity | 相談への回答（結論／原因／修正手順／確認方法／不明点） |
| `指示/` | `task-日時.md` | Claude → Antigravity | 作業の依頼（情報源の追加、キーワードの調整、臨時収集など） |
| `結果/` | `<ID>-result.md` | Antigravity → Claude | 回答・指示をどう処理したか（解決／一部解決／未解決＋確認結果） |
| `ダイジェスト/` | `一次情報ダイジェスト.md` | Antigravity → Claude | 最新のダイジェスト（収集のたびに上書き） |
| `設定/` | `集めたい情報.md` | 人・Claude → Antigravity | 集めたい情報の設定（いつでも書き換え可。§6） |

Claude 側の手順は `ichiji/CLAUDE_SIDE.md`（ドライブでは「Claude用手順書」）にあります。

### 流れ

```
【相談】Antigravity が行き詰まる（同じ目的で3回失敗など）
   → escalate.py が 依頼/ に相談資料を置く
   → ユーザーが Claude に「ichiji の連携フォルダの未回答の依頼に答えて」
   → Claude が 回答/ に書く
   → 次の定期実行の連携チェックで Antigravity が回答を取り込み、修正・確認
   → 結果/ に書き戻す（Claude が追跡できる）

【指示】ユーザーが Claude に「ichiji に○○の情報源を追加するよう指示して」
   → Claude が 指示/ に task-日時.md を置く
   → 次の定期実行で Antigravity がルールの範囲内で実行し、結果/ に書き戻す
```

- 連携チェックは定期実行の最初に毎回行います（`python ichiji/escalate.py --check`）。急ぎなら Antigravity に「連携チェックして」と頼めば即時に処理します
- 相談する条件: ①同じ目的の作業で3回失敗 ②試験が2回直しても通らない ③サイトの構成変更で直し方が判断できない ④仕様書に無い判断が要る（このときだけ Fable 5.2 を使い、使う前に一言報告）
- 相談資料に入るもの: 問題・試したこと・エラー（末尾200行）・直近の実行結果・失敗した情報源・試験結果・git の状態・`config.json`・指定した関連ファイル。冒頭に Claude への依頼文と、回答の置き場所・ファイル名が書かれているので、Claude は資料だけで作業できます
- APIキー・トークンらしき文字列は自動で伏せ字になります
- Claude からの回答・指示でも、Antigravity は `ichiji/`・`.agents/` 以外は変更しません。範囲外は実行せずユーザーに確認し、結果に「未実施（理由）」と書きます。同じ問題で2回相談しても直らなければ報告して止まります
- **急ぎの直接送信（任意）**: ユーザーが許可した場合（または環境変数 `ICHIJI_ESCALATE_SEND=1`）だけ、`--send` で Claude Opus 5.5 の API に直接送り、回答を 回答/ に保存します。PC の環境変数に `ANTHROPIC_API_KEY` が必要。費用は1回およそ数十円（資料1.5万トークン＋回答・思考1万トークン前後と仮定。入力 $4・出力 $20／100万トークン）

---

## 12. Google ドライブの構成と設定

### ドライブ上の構成

```
一次情報コレクター（ichiji）/
├─ はじめに                    … 全体の案内（Google ドキュメント）
├─ 移行仕様書                  … このファイルの Google ドキュメント版
├─ Claude用手順書              … CLAUDE_SIDE.md の Google ドキュメント版
├─ ファイル一式（原本）/        … スクリプト・設定・ルール・スキルの写し（リポジトリと同じ内容）
└─ 連携/                       … 環境変数 ICHIJI_DRIVE_DIR が指す場所（§11）
   ├─ 依頼/  回答/  指示/  結果/
   ├─ 設定/集めたい情報.md
   ├─ ダイジェスト/一次情報ダイジェスト.md
   └─ データベース/一次情報DB-<分類>.txt   … 検索用の記事データベース（§14）
```

- 正本はリポジトリです。ドライブの「ファイル一式（原本）」と Google ドキュメント版は写しなので、食い違ったらリポジトリを優先します
- `連携/` の中身はリポジトリ（公開）には入りません。ドライブの共有設定を変えない限り本人だけが見られます
- Claude が 回答/・指示/ に書くファイルは **Markdown のまま**（Google ドキュメントに変換しない）。変換すると、パソコン版ドライブの同期フォルダに本文のファイルとして現れず、Antigravity が読めません

### PC 側の設定（1回だけ）

1. パソコン版 Google ドライブを入れ、マイドライブを同期する（「ミラーリング」または「ストリーミング」どちらでも可）
2. 環境変数 `ICHIJI_DRIVE_DIR` に、同期先の `連携` フォルダのパスを設定する
   - Windows の例: `G:\マイドライブ\一次情報コレクター（ichiji）\連携`
   - Mac の例: `~/Library/CloudStorage/GoogleDrive-（アカウント）/マイドライブ/一次情報コレクター（ichiji）/連携`
3. Antigravity を再起動する（環境変数を読み直すため）
4. 確認: `python ichiji/escalate.py --check` がエラーにならず件数を表示する

---

## 13. 制約と未確認事項

- 一次情報サーチは、ドライブのコネクタが本文を返すときの記号の扱いに合わせて読み込んでいます。読めなかった行があれば件数を画面上部に表示します。件数が多いときは Claude に相談してください（§11）
- **未検証の点**: 次の3つは Antigravity 上でまだ実行していません。§7 の受け入れ試験で確かめてください
  - 定期タスクの中でブラウザが使えるか
  - スキルが説明文から自動で選ばれるか
  - 定期実行が別の作業フォルダ（worktree）で動いたときに push できるか
  - 定期実行の中で環境変数 `ICHIJI_DRIVE_DIR` が読めるか（読めない場合は、定期タスクのプロンプトにパスを書き足す）
- RSS取得は、この仕様書を作った環境からは官公庁サイトにつながらず、テスト用の配信データでしか確かめていません。最初の `--dry-run`（§7 #2）が実フィードでの初回確認になります
- ブラウザ型の3サイトは、ページ構成が変わると欄が見つからなくなります。その場合は `config.json` の `how` を書き直す
- TDnet は第三者の中継API（webapi.yanoshin.jp）経由です。停止した場合は企業情報の新着が止まります（`latest.json` で `ok: false` が続く）

---

## 14. 一次情報サーチ（ドライブを DB にした検索・質問 UI）

NotebookLM と同じ考え方（**決めた資料の中だけを根拠に答え、文ごとに出典を付ける**）で、ドライブの中身を検索・質問できるページです。

- 場所: claude.ai のアーティファクト「一次情報サーチ」（作成者本人だけが開けます）。ページの原本は `ichiji/search/index.html`
- 仕組み: ページが閲覧者本人の **Google Drive コネクタ** でドライブを読み、質問には **Claude** が答えます。API キーは不要、費用は claude.ai の利用枠内です

| 機能 | 中身 |
|---|---|
| 記事検索 | `連携/データベース/一次情報DB-<分類>.txt`（1行1記事の JSON）を読み込み、語（空白で AND、`-語` で除外）・分類・⭐重要・期間・発表元で絞り込む。リンクは発表元の原文 |
| 資料検索 | フォルダ内の資料（仕様書・手順書・ダイジェスト等）をドライブの全文検索で探し、該当箇所を表示 |
| 質問する | Claude が記事DB（出典 D番号）と資料（出典 S番号）を道具で検索し、根拠の中だけで答える。**出典の無い文は自動で削除**し、削除件数を表示。チェックを外した資料は根拠に使わない |

- データベースは収集のたびに `collect.py` が書き出します（`ICHIJI_DRIVE_DIR` が設定されているときだけ。GitHub Actions の実行では作られません）。中身は `published, category, important, source, title, link, matched_keywords, important_reasons` で、すべて公開されている見出しとリンクです
- 初回に「Google Drive の利用」と「Claude への質問」の許可を求められます。Google Drive コネクタが未接続なら claude.ai の設定 → コネクタで接続します
- **NotebookLM をそのまま使う場合**: notebooklm.google.com で新しいノートブックを作り、ソースに Google ドライブから「移行仕様書」「Claude用手順書」と `連携/データベース/` の `.txt`、`連携/ダイジェスト/` の `.md` を追加します。NotebookLM のソースは追加時点の写しなので、データ更新後は各ソースの「同期」が必要です（一次情報サーチは開くたびに最新を読みます）
