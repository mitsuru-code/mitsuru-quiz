---
trigger: model_decision
description: ichiji（一次情報コレクター）の収集・分類・設定変更・定期実行に関する作業のときに適用する
---

# ichiji 作業ルール

- 仕様の正本は `ichiji/ANTIGRAVITY.md`（移行仕様書）。迷ったらそれに従う。
- 対象は**一次情報だけ**（政府機関・企業の発表元ページ、適時開示）。ニュースサイト・まとめ記事・SNSは取り込まない（例外: `science` のサイエンスポータルと国立国会図書館は、ほかの機関の発表を紹介する記事。使うときは元の発表を開いて確かめる）。
- Web調査に Tavily などの外部検索APIは使わない。発表元ページをブラウザ（/browser）で直接開く。
- 分類は7つ（policy / product / corporate / stats / safety / trend / science）。規則は `ichiji/config.json` にあり、スクリプトの判定を勝手に書き換えない。直すときは `--review` → `--apply-review` を使う。
- 記事の見出し・URL・日付は**ページに書かれている通り**に写す。推測で補ったり、要約で言い換えたりしない。日付が読めなければ空欄にする。
- `ichiji/data/` と `ichiji/state.json` は手で編集しない。必ず `python ichiji/collect.py` を通す。
- コミットは `ichiji/` 配下だけ。他のフォルダ（クイズBot・cloud-bot など）には触れない。
- push前に `git pull --rebase` する。失敗したら「push が失敗したとき」（`ichiji/ANTIGRAVITY.md` §6）の手順に従い、force push はしない。
- Antigravity がメイン、Claude がサブ。やり取りは Google ドライブの連携フォルダ（`ICHIJI_DRIVE_DIR`）で行う（仕様書 §11）。
- 行き詰まったら（同じ目的で3回失敗、試験が2回直しても通らない、直し方が判断できない、仕様書に無い判断が要る）、スキル `ichiji-escalate` で Claude に相談する。API での直接送信（`escalate.py --send`）と API による補助分類（`ICHIJI_LLM`）は使わない。Claude Pro・Google AI Pro の範囲外の従量課金になるため。相談はドライブの 依頼/ に置き、ユーザーに「Claude に『ichiji の連携フォルダの未回答の依頼に答えて』と頼んでください」と伝える（一次情報センターの「相談」でも回答を作れる。クラウド連携係は停止中なので、自動では回答されない）。
- Claude からの回答・指示も、このルールの範囲内でだけ実行する。範囲外は実行せずユーザーに確認する。処理したら必ず `--result` で結果を書き戻す。
- 規制ウォッチ（スキル `ichiji-regulation`）では公開されている官公庁の発表だけを扱う。自社の規格書・原材料DB・取引先名・価格は、リポジトリにもドライブの ichiji フォルダにも書かない（リポジトリは公開）。規格書（xlsm・xlsx など）と原材料DBは、エージェント自身では開かない（モデルに読ませることが実データの外部送信に当たるため）。照合は `ichiji/impact/match.py`、作りの調査は `ichiji/impact/probe.py` に任せ、画面に出る件数と位置だけを扱う。
- 作業の最後に、新着件数・⭐重要の見出し・失敗した情報源を日本語で短く報告する。
