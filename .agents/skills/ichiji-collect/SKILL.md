---
name: ichiji-collect
description: 一次情報コレクター（ichiji）のRSS収集を実行し、規則で分類できなかった記事をエージェントが見直して反映し、結果をコミットする。「一次情報を更新」「ichijiを回して」「RSSを集めて」と言われたとき、または定期タスクから呼ばれたときに使う。
---

# ichiji-collect（RSS収集＋見直し）

リポジトリのルートで実行する。Python 3.10 以上（標準ライブラリのみで動く）。

## 手順

1. 最新化する
   ```bash
   git pull --rebase
   ```
   続けて、環境変数 `ICHIJI_DRIVE_DIR` が設定されていれば、スキル `ichiji-escalate` の「A. 連携チェック」を行う（Claude からの回答・指示の処理）。
2. RSSを収集する（更新間隔が来た情報源だけ取りに行く。全部取り直すなら `--force`）
   ```bash
   python ichiji/collect.py
   ```
   出力の「情報源 n/m 件成功」で、失敗した情報源の名前を控える。
3. 規則で分類できなかった記事を出す
   ```bash
   python ichiji/collect.py --review > ichiji/inbox/review-src.json
   ```
4. `ichiji/inbox/review-src.json` の各記事について、`ichiji/config.json` の各分類の `description` を基準に判定し、`ichiji/inbox/review.json` に書く。形式:
   ```json
   [{"id": "記事のid", "category": "policy|product|corporate|stats|safety|trend|science|other", "important": false}]
   ```
   - `other` は「どの分類にも当たらない」（イベント告知・事務連絡・人事異動の一覧など）。保存から外れる
   - `important: true` は、法律の成立・施行、閣議決定、業績予想の修正、M&A・TOB、リコール・自主回収、行政処分、家畜伝染病の発生など、**事業や生活への影響が大きいものだけ**
   - 迷うものは今の分類のまま（`category` に現在の値）にする
   - 対象が0件なら手順5は飛ばす
5. 反映する
   ```bash
   python ichiji/collect.py --apply-review ichiji/inbox/review.json
   ```
6. コミットして push する（`ichiji/` 配下だけ）
   ```bash
   git add ichiji/
   git diff --cached --quiet || git commit -m "ichiji: 一次情報を更新（Antigravity）"
   git push
   ```
   push が拒否されたら `ichiji/ANTIGRAVITY.md` §6 の手順で取り込み直す。
7. 報告する: 新着件数（分類別）、`ichiji/digest.md` の ⭐重要 のうち今回増えたもの、失敗した情報源、連携チェックの結果（処理した回答・指示、回答待ちの件数）。`ICHIJI_DRIVE_DIR` があればダイジェストは自動でドライブにも置かれる。

## 検査（報告の前に必ず）

- `python -m unittest discover -s ichiji -p "test_*.py"` が合格すること（不合格を2回直しても通らなければスキル `ichiji-escalate`）
- `review.json` の件数が `review-src.json` の件数と一致すること（判定漏れなし）
