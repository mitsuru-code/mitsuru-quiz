# 一次情報コレクター（ichiji）移行仕様書 — Google Antigravity 版

この文書は、Google Antigravity のエージェントに渡すだけで ichiji を稼働させるための仕様書です。人が読んでも、エージェントが読んでも同じ手順で進められるように書いています。

- 作成日: 2026-12-05
- 対象: Google Antigravity 2.0（App または IDE）と Antigravity CLI（`agy`）、Google AI Pro 加入アカウント
- 2026-12-19 改定: 毎朝の定期実行を、アプリの定期タスクから **CLI（`agy`）＋Windows のタスクスケジューラ**に切り替えた（Gemini CLI は 2026-06-18 で AI Pro 向けの提供を終え、Antigravity CLI に移行済み）。アプリは初回セットアップ・手動の作業・ブラウザ収集の手動実行に使う
- 2026-12-24 改定: 毎朝の定期実行で `agy` に頼むのを**記事の判定だけ**にし、反映・試験・コミット・push は `ichiji/daily.py` が行うようにした（§5-B (3)）
- 正本: このファイル。ルールとスキルの実体は `.agents/` にあります（§3）

---

## 0. 使い方（最初の1回）

1. Antigravity で、このリポジトリ（`mitsuru-quiz`）の**ルートフォルダ**をワークスペースとして開く。サブフォルダの `ichiji/` を開くと、ルールとスキルが読み込まれません
2. エージェントに次の文を送る

```
ichiji/ANTIGRAVITY.md を読んで、§5「エージェントが行うセットアップ」と §7「受け入れ試験」を上から順に実行してください。私の操作が必要な箇所（§5-B）では止まって、何をすればよいか教えてください。最後に §7 の結果を表で報告してください。
```

3. エージェントに言われた手作業（ブラウザの許可、毎朝の定期実行の登録＝§5-B (3)）をする

---

## 1. 目的と範囲

政府機関・企業の発表元・適時開示から**一次情報**を集め、7つの分類に振り分けて蓄積します。

| キー | 分類 | 主な中身 |
|---|---|---|
| `policy` | 政策・法令 | 法律の成立・改正・施行、閣議決定、パブコメ、税制、補助金 |
| `product` | 新商品・サービス | 新発売、リニューアル、販売開始、提供開始 |
| `corporate` | 企業情報（決算・IR） | 決算短信、業績修正、配当、M&A、TOB、役員人事、不祥事開示 |
| `stats` | 統計・経済指標 | 物価、雇用、GDP、金融政策、各種調査結果、白書 |
| `safety` | 安全・リスク・行政処分 | リコール・自主回収、食中毒、鳥インフル・豚熱、重大製品事故、措置命令 |
| `trend` | ファッション・流行 | 流行色、着こなし、トレンドの予測・大賞、流行語、ヒット番付、今年の一皿 |
| `science` | 科学・自然・文化 | 研究の成果、生き物・宇宙・海・森の発見、文化財・世界遺産（研究機関・大学・文化庁などの発表） |

**対象外**: ニュースサイト・まとめ記事・SNS（二次情報。例外は §2 の `science` の2つ）、PDF本文の数値の読み取り、Tavily などの外部検索API。

---

## 2. 全体構成（役割分担）

```
【PC が寝ていても動く】
┌─ GitHub Actions（毎時・無料）──────────────────────────────┐
│ RSS 38件＋RSSの無い16ページ（一覧ページから日付付きリンクを抽出）       │
│ → キーワード規則で7分類 → ichiji/data/ にコミット                   │
└────────────────────────────────────────────────┘
┌─ クラウド連携係（Claude のクラウド定期タスク・2026-12-29 から停止中）──────┐
│ GitHub の最新データをドライブ「連携/クラウド/」へ写す・相談に回答・状態を書く │
└────────────────────────────────────────────────┘
【PC が起きているときに動く】
┌─ Antigravity CLI（毎朝7:13・タスクスケジューラ・Google AI Pro の枠内）─┐
│ ① 規則で分類できなかった記事を判定（反映・試験・push はスクリプト）      │
│ ② 連携の未処理があれば処理（Claude の回答・ユーザーの指示・設定変更）    │
│ ③ クラウドで拾えなかったサイトがあればブラウザで補う → ④ 記録をドライブへ │
└────────────────────────────────────────────────┘
【どこからでも】一次情報センター（操作画面・アプリ。§14）で検索・質問・指示・相談の回答・状態確認
```

- 収集は PC と無関係に GitHub Actions が毎時行います（GitHub が混雑時に定時起動を間引くため、毎時11分と41分の2回起動して取りこぼしを減らしている）。クラウド側の詳細は `ichiji/CLOUD_WORKER.md`
- **クラウド連携係は 2026-12-29 から停止中です**（Google Drive コネクタが付いておらず、登録してから一度もドライブに書けていなかったため、ユーザーの判断で停止）。ドライブの更新は Antigravity の毎朝の実行が、相談への回答は Claude（ユーザーが「ichiji の連携フォルダの未回答の依頼に答えて」と頼む）か一次情報センターの「相談」が行います。この文書にある連携係の説明は、再開したときの動きです
- Antigravity は「判断が要る作業」「リポジトリの変更（設定の反映・修正）」「クラウドで拾えなかったページのブラウザ収集」を担当します。PC が寝ている間に出した指示は、次に PC が起きたときにまとめて処理されます
- GitHub Actions も止めて Antigravity だけで動かす方法は §9

### 情報源

| 方式 | 情報源 | 既定の分類 |
|---|---|---|
| RSS（Actions） | 首相官邸、e-Govパブコメ、デジタル庁、経済産業省、国土交通省、総務省、厚生労働省、農林水産省、金融庁 | policy |
| RSS（Actions） | 消費者庁 | safety |
| RSS（Actions） | 財務省、日本銀行 | stats |
| RSS（Actions） | TDnet適時開示（非公式の中継API経由。リンク先は各社の開示PDF） | corporate |
| RSS（Actions） | PR TIMES（分類キーワードに当たったものだけ） | product |
| RSS（Actions） | 総務省統計局 `https://www.stat.go.jp/whatsnew/news.rdf`（新着情報） | stats |
| HTML（Actions。拾えないときブラウザで補う） | e-Stat 新着統計 `https://www.e-stat.go.jp/whats-new`（各府省の統計の公表。統計局の分も出る） | stats |
| HTML（Actions。拾えないときブラウザで補う） | 食品安全委員会 `https://www.fsc.go.jp/` | safety |
| HTML（Actions。拾えないときブラウザで補う） | 公正取引委員会 `https://www.jftc.go.jp/houdou/pressrelease/index.html`（予備: 今年の報道発表・報道発表トップ・トップページ） | safety |
| RSS（Actions。見出しの条件 `title_include` に合うものだけ） | SHIBUYA109 lab.、ワールド、ジーユー（GU）、しまむら、きものやまと、LINEヤフー、メルカリ、楽天グループ、マイナビティーンズラボ、AMF（JC・JK流行語大賞）、LINEリサーチ、インテージ 知るギャラリー、クックパッド、ぐるなび、YouTube 公式ブログ（日本・英語） | trend |
| HTML（Actions。見出しの条件 `title_include` に合うものだけ） | 日本流行色協会（JAFCA）、オンワードホールディングス、Pinterest | trend |
| RSS（Actions。見出しの条件 `title_include` に合うものだけ） | JAXA、国立天文台、農研機構、京都大学（研究成果のページだけ）、文部科学省、科学技術振興機構、サイエンスポータル、国立国会図書館（カレントアウェアネス） | science |
| HTML（Actions。見出しの条件 `title_include` に合うものだけ） | 理化学研究所、海洋研究開発機構、国立極地研究所、森林総合研究所（研究最前線・プレスリリースの2ページ）、水産研究・教育機構、東京大学、名古屋大学、文化庁 | science |

HTML 型（`"type": "html"`）は、一覧ページの中で「日付（令和8年12月5日・2026年12月5日・2026.12.05・R8.12.5・12月5日）と同じ行、または直前の日付欄にあるリンク」を記事とみなします。メニューやフッターのリンクは日付が無いので拾いません。1件も拾えなかった回は `latest.json` に `ok: false` で残り、Antigravity がブラウザで補います（スキル ichiji-browser）。必要なら `"link_include"`（リンクURLの正規表現。RSS の情報源でも使えます）で対象を絞れます。6文字に満たないリンクの文字は「詳細」「PDF」などとみなし、同じ行の文字を見出しにします。名前そのものが短い情報源は `"title_min"`（見出しとみなす最少の文字数）で下げます（e-Stat は「家計調査」「生命表」のために 3）。

`title_include`（正規表現）を書いた情報源は、見出しが合う記事だけを採り、分類は既定の分類に固定します（`decided_by: rule`。見直しの対象にもなりません）。流行の情報源は告知や宣伝の多い配信なので、調査・予測・季節の新作だけを拾うために、科学の情報源は募集・行事・人事・会議の案内を除くために使います。`title_strip`（正規表現）を書くと、毎回付く飾り（「[プレスリリース]」「(研究成果)」など）を、見出しの条件を見る前に外します。

`science` の サイエンスポータル と 国立国会図書館 は、ほかの機関の発表を紹介する記事です。内容を使うときは、記事の中のリンクから元の発表を開いて確かめてください。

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
| `ichiji/CLOUD_WORKER.md` | クラウド連携係（PC が寝ていても動く部分）の手順と、PC を自動で起こす設定 | 手順の変更時 |
| `ichiji/search/index.html` | 一次情報センター（操作画面・アプリ）の原本。claude.ai のアーティファクトとして公開済み（§14） | 画面の変更時 |
| `ichiji/agy-daily.ps1` / `ichiji/daily.py` | 毎朝の定期実行（§5-B (3)）。前者は準備・最後の確認・記録、後者は判定の依頼・反映・試験・コミット・push | 仕様変更時のみ |
| `ichiji/test_*.py` | オフライン試験（件数は §7 #1 の合格条件を参照） | 仕様変更時のみ |
| `ichiji/data/<分類>.json` | 分類ごとの蓄積 | 手で編集しない |
| `ichiji/data/trivia.json` | 豆知識の題材になりそうな記事の一覧（§6「豆知識の題材」） | 自動生成 |
| `ichiji/digest.md` | スマホで読む要約（分類ごとの⭐重要と最新15件） | 自動生成 |
| `ichiji/latest.json` | 直近の実行結果（情報源ごとの成否） | 自動生成 |
| `ichiji/state.json` | 情報源ごとの最終取得時刻・既読ID | 手で編集しない |
| `ichiji/inbox/` | ブラウザ収集・見直し・相談資料の作業ファイル（gitの対象外） | 作業用 |
| `.agents/rules/ichiji.md` | Antigravity のルール（作業の約束事） | 運用方針の変更時 |
| `.agents/skills/ichiji-collect/SKILL.md` | スキル: RSS収集＋見直し＋コミット | 手順の変更時 |
| `.agents/skills/ichiji-browser/SKILL.md` | スキル: ブラウザ収集＋取り込み（続けて ichiji-collect の後半） | 手順の変更時 |
| `.agents/skills/ichiji-escalate/SKILL.md` | スキル: Claude との相互連携（連携チェック・相談・指示の処理。§11） | 手順の変更時 |
| `.agents/skills/ichiji-regulation/SKILL.md` | スキル: 規制ウォッチの記事から論点と影響キーを出典付きで抜き出す（§6「規制ウォッチ」） | 手順の変更時 |
| `ichiji/regulation/<id>.json` | 規制改正の論点と影響キー（公開情報だけ。自社データは書かない） | スキルが書く |
| `ichiji/regulation_extra.json` | 規制ウォッチに手で足す記事（自動で拾えなかった発表。公開情報だけ） | 取りこぼしが出たら |
| `ichiji/impact/match.py` | 規制の影響キーと原材料DB（CSV）を PC の中で照らし、要確認リストを出力先に書く（AI モデルを使わない。毎朝の実行の最後に自動で流れる。§6「規制ウォッチ」） | 照合の変更時 |
| `ichiji/impact/local.json` | 照合の設定（原材料DBと出力先の場所）。**git の対象外**。PC で `match.py --init` を実行して作る | PC で1回 |
| `ichiji/impact/local.state.json` | どの行を要確認リストに出したかの記録（目印だけ）。**git の対象外** | 照合が書く |
| `ichiji/impact/probe.py` | 規格書（xlsm・xlsx）の見出しの位置を PC の中で数える。値・ファイル名は出さない（次の段階の準備） | 仕様変更時のみ |
| `ichiji/impact/synonyms.json` | 照合に使う言葉の辞書（別の書き方・品目に入る食品名・字は含むが別のもの。公開の一般名だけ） | 取りこぼしや違うものへの当たりが出たら |
| `ichiji/impact/testset.tsv` | 辞書の試験セット（一般的な原材料名450語と正解の影響キー。実データではない） | 辞書の一般名を足したら |
| `.github/workflows/ichiji-collect.yml` | GitHub Actions の毎時実行 | §9 で止める場合のみ |

---

## 4. データ仕様

### 4-1. 記事レコード（`ichiji/data/<分類>.json` の `items[]`）

| 項目 | 内容 |
|---|---|
| `id` | `情報源キー-URLのSHA1先頭16桁`。重複排除のキー。URL の http と https だけが違うものは同じ記事として扱い、先に集めた1件だけを残す |
| `title` / `link` / `summary` | 見出し / 個別ページのURL（utm等は除去）/ 要約（RSSにあれば。200字まで） |
| `published` | 発表日時（JST、ISO 8601）。不明なら null |
| `source` / `source_kind` | 情報源名 / 政府・決算開示・企業発表・企業HP・団体・調査・研究機関・大学・紹介 |
| `category` | 7分類のキー |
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
[{"id": "記事のid", "category": "policy|product|corporate|stats|safety|trend|science|other", "important": false}]
```
- `other` は保存から外す。反映した記事は `decided_by: agent` になり、次回の見直し対象から外れる

### 4-4. 保存と間引き

- 保存期間 90日（企業情報は30日、流行は365日）、分類ごとの上限 500件（企業情報は1500件、流行は800件、科学は1200件）。規制ウォッチの記事は件数の上限では消さず、保存期間いっぱい残す（政策・法令は500件が約2週間分しかなく、論点を抜き出す前に消えるため）
- 既読IDは別に8000件保持し、間引いた記事を新着と誤認しない
- 同じリンクは1回だけ集める。ただし `"link_reused": true` の情報源（総務省統計局・e-Stat・食品安全委員会）は、公表日が新しければ次の回とみなして入れ替える。既読IDには `<ID>@<公表日>` を入れ、見出しが前の回と同じなら見直した判定を引き継ぐ

---

## 5. セットアップ

### 5-A. エージェントが行うセットアップ

1. 前提を確認する: `python3 --version`（3.10以上）、`git status`（ルートが `mitsuru-quiz`）、`git remote -v`（GitHubにpushできる認証があること。`git push --dry-run` で確認）
2. `.agents/rules/ichiji.md` と `.agents/skills/` の2つのスキルが読み込まれていることを確認する（Customizations の一覧に出る）
3. 作業フォルダを用意する: `mkdir -p ichiji/inbox`（`.gitignore` 済み）
4. 試験を実行する: `python -m unittest discover -s ichiji -p "test_*.py"` → 全件合格（2026-12-30 時点で86件）
5. 書き込みなしで実際に取得してみる: `python ichiji/collect.py --force --dry-run` → 失敗した情報源があれば名前を控える
6. §5-B をユーザーに案内し、完了を待つ
7. §7 の受け入れ試験を実行する

### 5-B. ユーザーが手で行う操作

**(1) ブラウザの準備** — どちらか一方

- **Antigravity App（個人アカウント）**: 内蔵ブラウザが使われるので準備不要
- **Antigravity IDE で Chrome を使う場合**: Chrome 144以上を起動 → アドレス欄に `chrome://inspect/#remote-debugging` → 「Allow remote debugging for this browser instance」をオン。エージェントが接続するときに Chrome が許可を求めるので60秒以内に Allow。IDE側に Node.js が必要（`npx` を使うため）

**(2) ブラウザの許可サイト**（クラウドで拾えなかったときの補完用） — Settings → Browser → Browser Subagent → Browser Actuation Rules → Execute URLs に次の7つを追加（確認なしで開けるようにする）

```
www.stat.go.jp
www.e-stat.go.jp
www.fsc.go.jp
www.jftc.go.jp
jafca.org
www.onward-hd.co.jp
newsroom.pinterest.com
```

科学・自然・文化（`science`）のページは、拾えない日があってもブラウザで補わない（次の回にクラウドがもう一度読む）ので、ここに足す必要はありません。

**(3) 毎朝の定期実行の登録（標準: CLI ＋タスクスケジューラ。アプリを開いていなくても動く）** — 下の (3') とは**両方登録しない**（二重に動く）

Antigravity CLI（`agy`）を入れてあれば、Windows のタスクスケジューラから毎朝 `ichiji/agy-daily.ps1` を呼びます。**`agy` に頼むのは記事の判定だけ**で、残りはスクリプトが行います。

| 順 | 行うこと | 担当 |
|---|---|---|
| 1 | 文字コードを UTF-8 にし、ドライブと git の設定を確かめ、`git pull --rebase` で最新にする | `agy-daily.ps1` |
| 2 | 規則で分類できなかった記事と判定の基準を依頼文に載せ、`agy -p`（モデル `claude-sonnet-5-5-medium` 固定）に分類を答えさせる。記事が無い日は頼まない。途中で止まったら、届かなかった分だけを合計3回まで頼み直す | `daily.py` → `agy` |
| 3 | 届いた判定を反映し、試験に通ったらコミット・push する。GitHub Actions と push がぶつかったら、最新の上でやり直す | `daily.py` |
| 4 | 連携の未処理か、クラウドで拾えなかったページがある日だけ、その作業を `agy` に頼む（無い日がほとんど） | `daily.py` → `agy` |
| 5 | 照合の設定（`ichiji/impact/local.json`）がある PC だけ: 規制の記録と原材料DB を照らし、まだ一覧に出していない行を出力先に書く（§6「規制ウォッチ」）。`agy` には頼まない | `daily.py` → `match.py` |
| 6 | 試験、ドライブへの写し（`collect.py --export`）、「判定:」の行の書き込み | `agy-daily.ps1` |

- **判定だけを頼む理由**: `agy` の無人実行では、git・通信・`G:` がサンドボックスの中から使えず、許可の無い操作を1つでも求めるとその場で打ち切られる。全部を任せていた 2026-12-20〜24 は、見直しのあった4日のうち3日、それぞれ別の所で止まった
- **記録**: `ichiji/inbox/logs/` の `agy-日時.log`（全体）と `agy-cli-日時-回数.log`（`agy` 自身の詳細）。30日で消える。全体の記録は毎回、ドライブの `連携/記録/毎朝の実行.md` にもまとめて置く（判定の一覧と直近5回分の全文）
- **ドライブの場所**: 環境変数 `ICHIJI_DRIVE_DIR` が空のときは、既定の場所 `G:\マイドライブ\一次情報コレクター（ichiji）\連携` が実在すればそれを使い、記録に「ドライブ: <パス>」（無ければ「ドライブ: なし」）と書く。別の場所に置いている場合はユーザー環境変数 `ICHIJI_DRIVE_DIR` に登録する。試験はドライブの設定を外して動くので、本物のドライブには書き込まない
- **前回の残り**: 収集結果のファイルが未コミットで残っていたら `git stash` に退避してから最新にする。それ以外の未コミットの変更があれば、実行せずに記録に書いて止まる
- **利用枠**: Claude 系モデルは Gemini とは別枠なので、アプリで使う Gemini の枠を減らさない
- **直したとき**: `daily.py` と `config.json` は `git pull` した日から効く。`agy-daily.ps1` は動き始めに読み込まれるので、効くのは次の回から

1. インストールと確認（初回のみ）: PowerShell で `irm https://antigravity.google/cli/install.ps1 | iex` → 開き直して `agy login` → `agy --version`。`agy` が見つからないときは `%LOCALAPPDATA%\agy\bin` を PATH に足す。リポジトリのフォルダで `git config user.name` と `git config user.email` が表示されることも確かめる（空ならコミットできないので、`git config user.name "名前"`・`git config user.email "メール"` で設定する。アプリは自分で名前を付けてコミットするが、CLI はこの設定を使う。未設定のときスクリプトは実行せずに記録に書いて止まる）
2. 試運転: リポジトリのルートで `agy -p "ichiji/ANTIGRAVITY.md の §7 の表の #1 だけを実行し、結果を1行で報告して" --model claude-sonnet-5-5-medium --mode auto --print-timeout 10m` →「86件合格」が返る（終了コードが 1 でも、PowerShell の `InitializeDefaultDrives` 警告だけなら問題なし）
3. タスクスケジューラに登録（PowerShell。パスは自分のリポジトリの場所に合わせる）:
   ```powershell
   $a = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument '-NoProfile -ExecutionPolicy Bypass -File "C:\AG作業\mitsuru-quiz\ichiji\agy-daily.ps1"'
   $t = New-ScheduledTaskTrigger -Daily -At 7:13
   $s = New-ScheduledTaskSettingsSet -WakeToRun -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 2)
   Register-ScheduledTask -TaskName 'ichiji-agy-daily' -Action $a -Trigger $t -Settings $s -Description 'ichiji 一次情報の毎朝収集（Antigravity CLI）'
   ```
   - サインインしている間だけ動く（画面ロック中は動く）。スリープ中は起こして動かす（`-WakeToRun`。電源オプションで「スリープ解除タイマーの許可」が有効であること）。電源が切れていた日は、次に起動したときに1回動く（`-StartWhenAvailable`）
4. その場で1回動かして確かめる: `Start-ScheduledTask -TaskName 'ichiji-agy-daily'` → 数分〜数十分後に `ichiji/inbox/logs/` の最新の記録に報告と「判定:」「終了」の行が出る。記録は UTF-8 なので、PowerShell 5.1 で見るときは `Get-ChildItem ichiji\inbox\logs\agy-2*.log | Sort-Object LastWriteTime | Select-Object -Last 1 | Get-Content -Encoding UTF8 -Tail 40`（`-Encoding UTF8` が無いと文字化けする）。「判定: コミット・push 済み・ドライブ更新 済み」なら合格（「試験 不合格」「ドライブ書き出し 失敗」「見直し残り N 件」が付いたら不合格）。照合の設定がある PC では、続けて「照合 新しい N 件」も付く。「照合 失敗」なら W: の接続を確かめる（次の回にもう一度行う）。GitHub に「ichiji: 一次情報を更新（Antigravity）」のコミットが出れば合格
5. やめるとき: `Unregister-ScheduledTask -TaskName 'ichiji-agy-daily' -Confirm:$false`

**(3') アプリの定期タスクで動かす（CLI が使えない場合の代替）** — Antigravity App の Scheduled Tasks パネル（またはエージェントとの会話で `/schedule`）。上の (3) を登録済みなら**登録しない**（二重に動く）

| 項目 | 値 |
|---|---|
| プロジェクト | mitsuru-quiz |
| スケジュール | `CRON_TZ=Asia/Tokyo 13 7 * * *`（毎朝7:13。正時は混むので13分） |
| プロンプト | 下の文 |

```
mitsuru-quiz リポジトリで一次情報の定期収集を行う。ichiji/ANTIGRAVITY.md の §6「毎日の流れ」に従い、まず連携チェック（スキル ichiji-escalate の A）で Claude からの回答・指示を処理し、続けてスキル ichiji-browser を実行する（クラウドで拾えなかったサイトだけブラウザで補う→取り込み→見直し→コミット→報告）。ブラウザが使えない場合はスキル ichiji-collect だけを実行し、その旨を報告に書く。Tavily などの検索APIは使わない。最後に、今回増えた⭐重要の見出しとリンク、失敗した情報源を日本語で報告する。
```

- アプリの定期タスクは **PCで Antigravity App が起動している間だけ**動きます。PC が寝ている間も、収集（GitHub Actions）は続きます。ドライブの更新は、次に PC が起きたときの毎朝の実行で行われます（クラウド連携係は停止中）。毎朝必ず動かしたい場合は PC を自動で起こす設定にします（`ichiji/CLOUD_WORKER.md` の最後）
- 夕方も回したい場合は、同じプロンプトで `CRON_TZ=Asia/Tokyo 47 16 * * 1-5`（平日16:47）を追加

---

## 6. 運用

### 毎日の流れ（毎朝の定期実行）

標準の方式（CLI ＋タスクスケジューラ）は §5-B (3) の表のとおり、スクリプトが順に進めます。アプリの定期タスクや手動で頼むときは、エージェントが次の順に行います。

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

### 規制ウォッチ（規制改正の影響チェックの入口。2026-12-19 追加）

- `config.json` の `regulation_watch` にある官庁（厚労省・農水省・消費者庁・食品安全委員会・e-Gov パブコメ・財務省・公取委）の記事で、食品の表示・アレルゲン・添加物・残留農薬・消費税率などの語を含むものは、分類を問わず⭐にし、理由に「規制:<語>」を付ける。制度の変更ではない日々の更新や個別企業への処分は `exclude` の語で外す。保存済みの記事にも、次の実行で印が付く
- `ichiji/digest.md` の先頭に「規制ウォッチ」の欄（直近14日）が出る。見直し（`--apply-review`）で other にされても、規制ウォッチの記事は外さない
- その下の「念のため確認」の欄（直近14日）は、規制の語に当たらなかった意見募集のうち、食品に関わる省庁・部局のものの件名（`regulation_watch.second_look`）。語のリストに無い規制の見落としに気づくためで、⭐は付けず、論点の抜き出しにも回さない。食品の規制だと分かったら `regulation_watch.keywords` に語を足す（保存済みの記事にも次の実行で印が付く）。印の無い記事は件数の上限で10日ほどで消えるので、週に1回は見る
- `python ichiji/collect.py --regulation` で、まだ抜き出していない記事を古い順に `ichiji/inbox/regulation.json` に書き出し、スキル `ichiji-regulation` が原文から論点と影響キーを出典付きで抜き出して `ichiji/regulation/` に置く。抜き出し済みの記事は次から出ない
- 自動で拾えなかった発表は `ichiji/regulation_extra.json` に足すと、同じ一覧に入る
- 自社の規格書・原材料DBとの照合（③）は、PC の中だけで行う別の手順で、結果はリポジトリにもクラウドにも置かない。最初はコンビニ事業（原材料DB）だけを対象にする
- 照合の設定は、PC で1回 `python ichiji/impact/match.py --init "原材料DB.csv の場所" --out "出力先"` を実行して作る
- 照合は毎朝の実行が最後に自動で行い、まだ一覧に出していない行だけを書く（§5-B (3) の表の5）。Antigravity には頼まない（サンドボックスの中からは W: も git も見えず、実データをモデルに渡さないため）。手で動かすときは、ふつうの PowerShell で `python ichiji/impact/match.py`
- 照合は文字列の一致だけで行い、AI モデルには渡さない。要確認リストは `local.json` の出力先（W: など）にだけ書き、画面と記録には件数だけ出す（`--breakdown` を付けると、規制ごと・影響キーごとの件数も出る）。公布・施行済みの規制は、経過措置が終わる日まで毎回使う。出力先がリポジトリの中だと止まる。詳しくは `ichiji/impact/README.md`
- 要確認リストの「確認結果」は担当者が原本（規格書）を見て記入する。照合は候補を出すだけで、影響の有無は決めない

### 豆知識の題材（2026-12-26 追加）

- 集めた記事のうち、豆知識の題材になりそうなものを `ichiji/data/trivia.json` に自動でまとめる（食べ物・暮らしと季節・ことばと歴史・生き物・植物と森・宇宙と地球の順。直近60日）。AI は使わず、見出しの語で選ぶ。中身が変わった回だけ書き直す
- 選び方は `config.json` の `trivia`。欲しい題材が入らないときは `topics` に語を足し、向かない記事が続けて入るときは `exclude` に語を足す
- これは題材の候補で、豆知識にするかどうかと事実の確認は、使う側が元のページ（`link`）を開いて行う

### 分類の精度を上げる

- 同じ誤りが2回出たら `config.json` のキーワードに反映する（`keywords` は分類用、`important_keywords` は⭐判定用、`exclude_keywords` は除外）
- 見直し（エージェントの判定）の誤りは、同じく `config.json` の `review_rules`（判定の基準）に反映する。毎朝の依頼文とスキル `ichiji-collect` は、どちらもここを読む
- 変更後は必ず `python -m unittest discover -s ichiji -p "test_*.py"` を通す。`test_collect.py` の見出しは分類の試験セットを兼ねています

---

## 7. 受け入れ試験

エージェントは次を順に実行し、結果を表で報告する。

| # | 確認内容 | 合格条件 |
|---|---|---|
| 1 | `python -m unittest discover -s ichiji -p "test_*.py"` | 全件合格（2026-12-30 時点で86件） |
| 2 | `python ichiji/collect.py --force --dry-run` | 情報源の成功が54件中48件以上。失敗した情報源の名前を報告 |
| 2b | `python ichiji/collect.py --validate` | 「問題なし（RSS 38 / HTML 16 / ブラウザ 0 / …）」 |
| 2c | HTML 型の取得 | #2 の結果で 経済産業省・e-Stat 新着統計・食品安全委員会・公正取引委員会 がそれぞれ min_items 件以上、日本流行色協会・オンワードホールディングス・Pinterest と、科学の9ページ（理研・海洋研究開発機構・極地研・森林総研2・水産研究・教育機構・東大・名大・文化庁）が失敗していない。0件の情報源は名前を報告（科学以外はブラウザ補完の対象になる） |
| 3 | ルールとスキルの読み込み | Customizations にルール `ichiji` とスキル4つ（ichiji-collect / ichiji-browser / ichiji-escalate / ichiji-regulation）が表示される |
| 4 | ブラウザ収集（スキル ichiji-browser を1回、手動で実行） | 3つのサイトから各1件以上を `browser.json` に書けた。無作為の3件で見出し・日付がページと一致 |
| 5 | 取り込み | `--import` で警告なし。新着が `ichiji/digest.md` に出る |
| 6 | 見直し | `review.json` の件数が `review-src.json` と一致し、`--apply-review` が完了 |
| 7 | コミット・push | GitHub上に「ichiji: 一次情報を更新（Antigravity）」のコミットが出る。`ichiji/` 以外の変更を含まない |
| 8b | 検索用データベース | `ICHIJI_DRIVE_DIR` を設定した状態で収集（#5）した後、ドライブの `連携/データベース/` に `一次情報DB-policy.txt` など7ファイルがあり、各行数が `ichiji/data/<分類>.json` の件数と一致。一次情報センター（§14）で記事が表示される |
| 8c | クラウド連携係・操作画面 | （連携係の停止中は、「指示を出す」の確認だけ行う）一次情報センターの「状態」で「今すぐ更新」→ 数分後にドライブの `連携/クラウド/データベース/` に7ファイルと `連携/クラウド/状態.md` ができる。「指示を出す」で置いた指示書を、次の連携チェックで処理し `連携/結果/` に書く |
| 8 | 連携（ドライブ） | `python ichiji/escalate.py --problem "受け入れ試験" --no-tests` で依頼がドライブの `連携/依頼/` に出る → Claude に「ichiji の連携フォルダの未回答の依頼に答えて」と頼み、`連携/回答/` に回答が出る → `--check` で「回答あり・未処理 1 件」→ `--result … --status 解決 --note "受け入れ試験"` で 0 件に戻る |
| 9 | 毎朝の定期実行（§5-B (3)） | 翌朝7:13の実行後、`ichiji/inbox/logs/agy-日時.log` に「判定: コミット・push 済み・ドライブ更新 済み」の行があり、GitHub に「ichiji: 一次情報を更新（Antigravity）」のコミットが出ている（見直すものが無い日は「判定: コミットなし・ドライブ更新 済み」。「見直し残り N 件」が付いていたら不合格。終了コード 0 だけでは合格にしない。照合の設定がある PC では「照合 新しい N 件」が続く）。アプリの (3') を使う場合は、実行結果が会話一覧に残り #4〜#7 と同じ結果になっている |

#9 は翌日にしか確認できません（`Start-ScheduledTask -TaskName 'ichiji-agy-daily'` でその場でも確かめられる）。ブラウザで補う作業は見直しのあとに頼むので、定期実行の中でブラウザが動かなくても見直しは終わります。その場合は、ブラウザ収集を朝に手動で「スキル ichiji-browser を実行して」と頼む運用に切り替えます。

---

## 8. 費用（2026-12-05 時点）

| 項目 | 費用 | 根拠・注意 |
|---|---|---|
| GitHub Actions（毎時のRSS取得） | **0円** | リポジトリが公開のため標準ランナーは無料。定時起動の回は中で1時間おきに取得を繰り返す（最大約4時間）ため、非公開にすると無料枠（Freeプランで月2,000分）を超える。非公開にする場合は `.github/workflows/ichiji-collect.yml` の `PASSES=5` を `1` に戻す |
| クラウド連携係（1日2回） | **追加0円** | claude.ai の利用枠内（1回数分）。一次情報センターでの質問・回答案の作成も同じ枠を使う |
| Antigravity CLI（1日1回の定期実行） | **追加0円** | Google AI Pro の枠内（5時間ごとに回復・週の上限あり。枠の数字は非公表）。モデルは `claude-sonnet-5-5-medium` 固定で、Gemini とは別枠（「Claude and GPT models」）を使うため、アプリで使う Gemini の週枠を減らさない。残りは `agy usage` で確認。毎時回すと枠を圧迫するので1日1〜2回を推奨 |
| Gemini API・Claude API | **使わない** | Claude Pro・Google AI Pro の範囲外の従量課金。既定オフのまま。見出しの見直しは Antigravity、相談の回答は、ユーザーが Claude に頼むか、一次情報センターで作る |

**この構成は Claude Pro と Google AI Pro の範囲に収まります。** 追加の支払いが起きるのは、下の API を自分で有効にした場合だけです。利用枠を節約するため、クラウド連携係のモデルは Claude Sonnet 5.5 に固定しています（`claude-sonnet-5-5`）。

**参考: API を使う場合**（この運用では使わない。GitHub Actions で規則外の見出しを自動判定する仕組みだけ残してある）

- モデル: `gemini-3.8-flash`（固定）。料金は100万トークンあたり入力 $0.75・出力 $3.75、**2027-01-01から入力 $1.50**に値上げ（公式料金ページ）。出力の新料金はページで確認できず、同じく倍の $7.50 と仮定
- 無料枠あり（回数制限付き）。ただし無料枠では送った内容が Google のサービス改善に使われる場合があります（送るのは公開済みの見出しだけです）
- 試算（毎時・1回20見出し、入力1,500＋出力1,000トークン（思考を含む）×月720回 ≒ 入力110万・出力70万トークン）: 2027年以降の料金で **月 約$7（約1,000円）**
- 同じ試算で Claude Haiku 5.5 なら月 約$0.5（約70円）。Google AI Pro の加入は Gemini API の料金とは別請求です
- 有効化: GitHub の Settings → Secrets に `GEMINI_API_KEY`、Variables に `ICHIJI_LLM=1` と `ICHIJI_LLM_PROVIDER=gemini`

---

## 9. 完全移行（GitHub Actions も止める場合）

PCを常に起動しておける場合だけ選んでください。PCを閉じると収集が止まります。

1. GitHub → Actions → **ichiji-collect** → 右上の「…」→ Disable workflow
2. 定期実行を2本にする
   - RSS: タスクスケジューラに3時間ごと（毎時21分起点）のタスクを足し、`agy -p "スキル ichiji-collect を実行し、報告する。" --model claude-sonnet-5-5-medium --mode auto --print-timeout 30m` を呼ぶ（アプリの場合は `CRON_TZ=Asia/Tokyo 21 */3 * * *`）
   - ブラウザ: §5-B (3) のまま（毎朝7:13）
3. 企業情報・安全リスクは本来毎時ですが、AI Pro の枠を考えて3時間ごとにしています。足りなければ `config.json` の `every_hours` と定期タスクの間隔を合わせて調整

戻すときは、ワークフローを Enable にして RSS の定期実行を削除します。

---

## 10. 戻し方

- Antigravity での運用をやめる: `Unregister-ScheduledTask -TaskName 'ichiji-agy-daily' -Confirm:$false`（アプリの定期タスクを使っている場合はそれを削除）。GitHub Actions の RSS 収集はそのまま続く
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
| `記録/` | `毎朝の実行.md` | Antigravity → Claude | 毎朝の実行の判定の一覧と、直近5回分の記録（`agy-daily.ps1` が実行のたびに上書き。止まった日も残る） |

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
- **直接送信（`--send`）は使いません**: Claude API の従量課金（1回およそ数十円）になり、Claude Pro の範囲外のためです。急ぎのときは一次情報センターの「相談」で回答を作ります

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
   ├─ ダイジェスト/一次情報ダイジェスト.md   … Antigravity が書く写し
   ├─ データベース/一次情報DB-<分類>.txt   … Antigravity が書く検索用データベース（§14）
   ├─ 記録/毎朝の実行.md                   … 毎朝の実行の判定の一覧と直近の記録（agy-daily.ps1 が書く）
   └─ クラウド/                          … クラウド連携係が書く（PC が寝ていても更新）
      ├─ ダイジェスト/  データベース/       … 上と同じ形式。操作画面は分類ごとに新しい方を使う
      └─ 状態.md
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

- **HTML 型の実サイト結果（2026-12-06 の最初の Actions 実行）**: 食品安全委員会は23件取得（締切日・開催日を発表日として拾う誤りがあったため、締切日を除き、2日より先の日付は捨てるよう修正済み）。総務省統計局は新着欄を拾えず1件だけ（`min_items: 3` に届かないので失敗扱いになり、ブラウザ収集で補う）。公正取引委員会は GitHub のサーバーからだと 403 で拒否される（ブラウザ収集で補う）。
- **統計局・公取委の工夫（2026-12-06）**: ①予備URL（`alt_urls`）を順に試す（統計局は「新着情報」一覧ページを先に、公取委は今年の報道発表ページ等を予備に）②ブラウザと同じ Accept 系の見出しを付ける（名乗りの User-Agent は変えない）③統計の公表を広く拾うため e-Stat 新着統計を追加 ④拾えなかったページの写しを `ichiji/debug/<key>.html` に自動保存。写しがあれば、Claude に「ichiji/debug の写しを見て抽出を直して」と頼むだけで直せる
- **結果（2026-12-06 の2回目の Actions 実行）**: e-Stat 新着統計は40件取得（1件の公表に e-Stat と省庁の2つのリンクがあったため、`link_include` で e-Stat 側だけにした）。統計局は自動保存された写しから、トップページに **RSS（`/whatsnew/news.rdf`）** があると分かったので RSS 型に切り替えた。あわせて `<time datetime>` の日付を中のリンクに引き継ぐよう抽出を改良（写しの実ページで6件取れることを確認）
- 公取委は、予備URLと見出しを付けても全URLが 403。GitHub のサーバー（海外のIP）を拒否していると考えられるため、Antigravity のブラウザ収集（PC は国内）で補う運用です。利用者になりすます User-Agent の偽装はしません
- 当初の RSS 14件は最初の Actions 実行ですべて取得できました（2026-12-22 に足した流行の RSS 14件は、足した後の最初の実行で確かめる）
- **クラウド連携係の Google Drive コネクタ**: 定期タスクを Claude Code から登録した場合、コネクタが付かないことがあります。claude.ai のスケジュール（定期タスク）の画面で「ichiji クラウド連携係」に Google Drive コネクタを付けてください。付いていないと、連携係は「Google Drive コネクタが使えません」と報告して終わります
- 一次情報センターは、ドライブのコネクタが本文を返すときの記号の扱いに合わせて読み込んでいます。読めなかった行があれば件数を画面上部に表示します。件数が多いときは Claude に相談してください（§11）
- **未検証の点**: 次は Antigravity 上でまだ確かめていません。§7 の受け入れ試験で確かめてください
  - CLI（`agy -p`）の無人実行の中でブラウザが使えるか（見直しは先に終わるので、使えない日も影響しない）
  - スキルが説明文から自動で選ばれるか
  - 定期実行が別の作業フォルダ（worktree）で動いたときに push できるか
  - 定期実行の中で環境変数 `ICHIJI_DRIVE_DIR` が読めるか（読めない場合は、定期タスクのプロンプトにパスを書き足す）
- ブラウザ型の3サイトは、ページ構成が変わると欄が見つからなくなります。その場合は `config.json` の `how` を書き直す
- TDnet は第三者の中継API（webapi.yanoshin.jp）経由です。停止した場合は企業情報の新着が止まります（`latest.json` で `ok: false` が続く）

---

## 14. 一次情報センター（操作画面・アプリ）

Antigravity と Claude をつなぐ操作画面です。ドライブを DB にした検索と、NotebookLM と同じ考え方（**決めた資料の中だけを根拠に答え、文ごとに出典を付ける**）の質問に加え、指示・相談・状態をここで扱います。

- 場所: claude.ai のアーティファクト「一次情報センター」（作成者本人だけが開けます）。原本は `ichiji/search/index.html`
- 仕組み: 閲覧者本人の **Google Drive コネクタ**でドライブを読み書きし、**Claude Code のスケジュール**でクラウド連携係を操作し、質問・回答案は **Claude** が作ります。API キーは不要、費用は claude.ai の利用枠内です

| 画面 | できること |
|---|---|
| 上部のタイル | データ更新時刻／クラウド連携係の次回実行／未回答の相談の件数／PC 起動待ちの指示の件数 |
| 検索・質問 | 記事DB（`一次情報DB-<分類>.txt`。`連携/データベース/` と `連携/クラウド/データベース/` のうち分類ごとに新しい方）を語・分類・⭐・期間・発表元で検索。資料の全文検索。出典付きの質問（出典の無い文は削除し件数を表示） |
| 指示を出す | 注目キーワードの追加・情報源の追加/停止・除外語・臨時収集・自由記述を、書式どおりの指示書（`連携/指示/task-日時.md`）にして置く。送る前に中身を確認できる |
| 相談・結果 | Antigravity の相談（`連携/依頼/`）の一覧と回答状況。Claude に回答案を作らせ、直してから `連携/回答/` に保存。Antigravity の処理結果（`連携/結果/`）を読む |
| 状態 | クラウド連携係の次回・前回、今すぐ更新・一時停止/再開。`連携/クラウド/状態.md` の表示。アプリのインストールと通知 |

- **アプリ化**: Claude デスクトップアプリでこの画面を開くと「アプリとしてインストール」ボタンが出ます。入れると専用のウィンドウとアイコンで開け、未回答の相談の件数がアイコンのバッジに出ます。「通知・トレイ・ショートカットをオンにする」を押すと、未回答の相談が増えたときの通知、タスクトレイ（Mac はメニューバー）の常駐アイコン（未回答・PC起動待ちの件数と各画面へのメニュー）、どこからでも呼び出せるショートカット Alt+Shift+I が使えます。アプリを開いている間は15分ごとにドライブを読み直します。スマホでは Claude アプリでこのページを開きます
- 初回に「Google Drive」「Claude Code のスケジュール」「Claude への質問」の利用許可を求められます
- **NotebookLM をそのまま使う場合**: notebooklm.google.com で新しいノートブックを作り、ソースに「移行仕様書」「Claude用手順書」と `連携/クラウド/データベース/` の `.txt`、`連携/クラウド/ダイジェスト/` の `.md` を追加します。NotebookLM のソースは追加時点の写しなので、更新後は各ソースの「同期」が必要です
