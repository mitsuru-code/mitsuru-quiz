---
name: ichiji-regulation
description: 規制ウォッチ（食品の表示・アレルゲン・添加物・残留農薬などの制度変更）の記事の原文を読み、何が・いつから・何が対象かと、自社の規格書と照らすための「影響キー」を出典付きで抜き出して ichiji/regulation/ に保存する。「規制改正の論点を抜き出して」と言われたとき、または毎朝の実行で新しい規制ウォッチの記事があったときに使う。
---

# ichiji-regulation（規制改正の論点と影響キーの抜き出し）

規制改正の影響チェックの「② 論点の抜き出し」を行う。扱うのは**公開されている官公庁の発表だけ**。自社の規格書・原材料DB・取引先名・価格はこのスキルでは読まないし、書かない（照合は PC の中だけで行う別の手順。リポジトリは公開）。Tavily などの検索APIは使わない。

## 手順

1. `git pull --rebase` → `python ichiji/collect.py --regulation`（直近14日の規制ウォッチの記事が `ichiji/inbox/regulation.json` に出る）
2. 一覧のうち `ichiji/regulation/<id>.json` がまだ無いものを、古い順に**1回に最大5件**選ぶ
3. 各記事の `link` を開いて原文を読む。ページに本文の PDF・告示・新旧対照表・別紙へのリンクがあれば、それも開く（意見募集は「案の概要」「新旧対照表」を優先）
4. `ichiji/regulation/<id>.json` に次の形式で書く（UTF-8。ページに書かれていないことは書かず、分からない欄は「不明」）

```json
{
  "id": "記事の id（regulation.json のまま）",
  "title": "見出し（そのまま）",
  "link": "記事のURL",
  "published": "YYYY-MM-DD",
  "source": "発表元",
  "stage": "案（意見募集）| 公布 | 施行 | 通知・Q&A | 会議・検討 | 評価 | その他",
  "what": "何が変わるか（1〜3文。原文の言葉を使う）",
  "effective": "施行・適用の日 YYYY-MM-DD、経過措置の終わり、または「不明」",
  "deadline": "意見募集の締切 YYYY-MM-DD（無ければ空欄）",
  "targets": [
    {"type": "添加物 | アレルゲン | 農薬 | 表示項目 | 規格基準 | 器具・容器包装 | その他",
     "name": "原文の正式名",
     "aliases": ["別名・表示で使う名前・略称（原文や公的な資料にあるものだけ）"],
     "detail": "対象の食品・基準値・使用量の上限など（原文どおり、単位付き）"}
  ],
  "relevance": "高 | 中 | 低",
  "relevance_reason": "惣菜・麺の原材料や表示に関係しそうか、の理由（1文）",
  "evidence": [{"url": "根拠のURL（PDFなら PDF のURL）", "where": "ページ番号・節・表の番号", "quote": "原文の短い引用（80字以内）"}],
  "extracted_at": "YYYY-MM-DDTHH:MM+09:00"
}
```

- `targets` は、自社の原材料・規格書と照らすための**影響キー**。物質名・アレルゲン名・表示の項目名など、規格書に書かれていそうな名前にする。会議の開催案内や評価結果だけで、変わる中身が書かれていなければ空の配列にして `relevance` を「低」にする
- `what`・`effective`・`targets` の中身には、必ず `evidence` のどれかが裏付けになっていること。**出典の無い記述は書かない**
- 基準値・アレルゲン名は原文から一字一句写す（単位を省かない、言い換えない）
- 自社や取引先のこと（「当社の〇〇が対象」など）は書かない

5. 検査（コミットの前に必ず）
   - 今回書いたファイルから1件を選び、`evidence` の URL を開き直して `quote` が原文にあることを確かめる。無ければそのファイルを書き直す
   - `python -m json.tool ichiji/regulation/<id>.json` で全ファイルが読めること
6. `git add ichiji/regulation/ && git commit -m "ichiji: 規制改正の論点を抜き出し（Antigravity）" && git push`（push が失敗したら `ichiji/ANTIGRAVITY.md` §6 の手順。force push はしない）
7. 報告: 抜き出した件数、`relevance` が「高」のものの見出し・what・effective、開けなかった原文

## やらないこと

- 自社の規格書・原材料DB（W:）を開くこと、照合すること（別の手順。PC の中だけで行い、結果はリポジトリに書かない）
- 推測での補完、原文に無い基準値や日付の記入
- `ichiji/` と `.agents/` 以外の変更
