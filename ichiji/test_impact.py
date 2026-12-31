"""規制改正の影響チェック（照合、ichiji/impact/match.py）の試験。実データは使わず、作り物の原材料DBで確かめる。"""
import csv
import io
import json
import shutil
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent / "impact"))
import match  # noqa: E402
import probe  # noqa: E402

NOW = datetime(2026, 12, 19, 9, 0, tzinfo=match.JST)
DB = [["X社コード", "原材料名", "荷姿", "アレルゲン", "一般生菌", "納入期限", "使用期限", "開封後", "ソース", "最終更新日"],
      ["A001", "クルミ（刻み）", "1kg", "くるみ", "", "", "", "", "a.xlsm", "2026-01-01"],
      ["A002", "乳化剤製剤", "1kg", "大豆", "", "", "", "", "b.xlsm", "2026-01-01"],
      ["A003", "かき揚げ", "1kg", "えび、卵、乳、小麦", "", "", "", "", "c.xlsm", "2026-01-01"],
      ["A004", "着色料（二酸化チタン）", "1kg", "なし", "", "", "", "", "d.xlsx", "2026-01-01"],
      ["A005", "ＳＯＢＡ　つゆ", "1L", "そば", "", "", "", "", "e.xlsm", "2026-01-01"]]


def reg(rid, targets, relevance="高", published="2026-12-10"):
    return {"id": rid, "title": f"見出し{rid}", "published": published, "effective": "2027-04-01",
            "relevance": relevance, "targets": targets}


def write_xlsx(path, sheets):
    """試験用の最小の xlsx。文字列は共有文字列（1つ目はふりがな付き）で書く。"""
    main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    texts = [t for _, cells in sheets for t in cells.values()]
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("xl/workbook.xml", f'<workbook xmlns="{main}" xmlns:r="{rel}"><sheets>' + "".join(
            f'<sheet name="{name}" sheetId="{n}" r:id="rId{n}"/>' for n, (name, _) in enumerate(sheets, 1)) + "</sheets></workbook>")
        z.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + "".join(
            f'<Relationship Id="rId{n}" Target="worksheets/sheet{n}.xml"/>' for n in range(1, len(sheets) + 1)) + "</Relationships>")
        z.writestr("xl/sharedStrings.xml", f'<sst xmlns="{main}">' + "".join(
            f"<si><r><t>{t[:2]}</t></r><r><t>{t[2:]}</t></r><rPh sb=\"0\" eb=\"1\"><t>フリガナ</t></rPh></si>" for t in texts) + "</sst>")
        at = 0
        for n, (_, cells) in enumerate(sheets, 1):
            body = ""
            for ref in cells:
                body += f'<row><c r="{ref}" t="s"><v>{at}</v></c></row>'
                at += 1
            z.writestr(f"xl/worksheets/sheet{n}.xml", f'<worksheet xmlns="{main}"><sheetData>{body}</sheetData></worksheet>')


class ImpactTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.db = self.tmp / "原材料DB.csv"
        with open(self.db, "w", encoding="utf-8-sig", newline="") as f:
            csv.writer(f).writerows(DB)
        self.out = self.tmp / "出力"
        self.cfg = {"division": "コンビニ事業", "db_csv": str(self.db), "out_dir": str(self.out),
                    "columns": {"code": 1, "name": 2, "allergen": 4, "source": 9, "updated": 10}}
        self.cfg_path = self.tmp / "local.json"
        self.cfg_path.write_text(json.dumps(self.cfg, ensure_ascii=False), encoding="utf-8")
        self.words = match.load_words()

    def hits(self, targets):
        _, rows = match.read_db(self.cfg)
        return match.match([reg("r1", targets)], rows, self.words)[0]

    def by_name(self, target, names, allergen=""):
        """作り物の原材料名のうち、その影響キーに当たったもの。"""
        rows = [{"line": n, "code": "", "material": x, "allergen": allergen, "source": "", "updated": ""} for n, x in enumerate(names, 2)]
        hits, grouped, _ = match.match([reg("r1", [target])], rows, self.words)
        return [h["material"] for h in hits], [n for _, _, n in grouped]

    def test_normalizes_kana_width_and_synonyms(self):
        codes = lambda h: sorted({x["code"] for x in h})  # noqa: E731
        self.assertEqual(codes(self.hits([{"type": "アレルゲン", "name": "くるみ"}])), ["A001"])      # ひらがな・カタカナ
        self.assertEqual(codes(self.hits([{"type": "添加物", "name": "酸化チタン"}])), ["A004"])     # 別名の辞書
        self.assertEqual(codes(self.hits([{"type": "その他", "name": "soba"}])), ["A005"])          # 全角・半角と大文字
        self.assertEqual(codes(self.hits([{"type": "アレルゲン", "name": "卵"}])), ["A003"])        # 1文字はアレルゲン欄の区切りで一致

    def test_one_char_does_not_match_inside_words(self):
        codes = sorted({x["code"] for x in self.hits([{"type": "アレルゲン", "name": "乳"}])})
        self.assertEqual(codes, ["A003"])  # 「乳化剤」（A002）には当てない
        milk = {"type": "アレルゲン", "name": "乳"}
        self.assertEqual([len(self.by_name(milk, ["ソース"], a)[0]) for a in ("卵 乳　小麦", "卵;乳", "卵+乳", "乳化剤 卵")], [1, 1, 1, 0])   # 区切りの書き方が違っても分ける

    def test_similar_words_are_not_mixed_up(self):
        for name, same, other in (("もも", ["白桃缶", "もも果汁"], ["鶏もも肉", "国産若鶏モモ", "豚もも", "すもも", "いももち"]),
                                  ("すもも（プルーンを含む。）", ["ドライプルーン"], ["スライスモモ肉"]),
                                  ("ぶどう", ["ぶどう果汁", "レーズン"], ["ぶどう糖", "果糖ぶどう糖液糖", "海ぶどう"]),
                                  ("ねぎ（リーキを含む。）", ["青ねぎ", "刻み葱"], ["たまねぎ", "玉ねぎスライス", "玉葱", "ブルーベリーキムチ"]),
                                  ("そば", ["そば粉", "日本蕎麦", "生そば-1kg"], ["焼きそば", "焼そばソース", "中華そば", "そばつゆ", "みそバター"]),
                                  ("にら", ["冷凍ニラ", "刻みにら"], ["バニラ香料", "かにラーメン"]),
                                  ("いんげん", ["いんげん豆"], ["さやいんげん"]),
                                  ("うめ", ["ねり梅", "うめ酢"], ["そうめん", "とうめん"]),
                                  ("なす", ["揚げ茄子", "なす"], ["バナナスライス", "セモリナスパゲッティ", "ツナスライス"]),
                                  ("びわ", ["びわ缶"], ["えびわんたん", "わさびわかめ"]),
                                  ("西洋わさび", ["ホースラディッシュ"], ["だいこん", "葉わさび"]),
                                  ("だいこん類（ラディッシュを含む。）の根", ["切干大根", "たくあん"], ["かいわれ大根", "大根の葉", "ホースラディッシュ"]),
                                  ("カシューナッツ", ["カシューペースト"], ["いかシューマイ"]),
                                  ("くわい", ["くわい水煮"], ["ちくわいそべ揚げ"]),
                                  ("その他のスパイス", ["黒胡椒", "クミンパウダー", "和からし"], ["ポークミンチ", "たけのこしょうゆ漬", "からし高菜"])):
            self.assertEqual(self.by_name({"type": "規格基準", "name": name}, same + other), (same, []), name)
        # 「焼そば」と「そば粉」が同じ欄にあれば、そば粉の方で当てる
        self.assertEqual(self.by_name({"type": "アレルゲン", "name": "そば"}, ["焼そば用そば粉"])[0], ["焼そば用そば粉"])

    def test_writing_variants_and_single_kanji(self):
        """小さい字・のばす棒の書き方の違い。1文字の漢字は、辞書で決めた字だけ部分一致に使い、ほかは区切りごとに比べる。"""
        for name, same, other in (("カシューナッツ", ["カシユーナツツ", "ｶｼｭｰﾅｯﾂ"], []), ("ブロッコリー", ["ブロツコリ-", "ブロッコリ−"], []),
                                  ("米（玄米をいう。）", ["米（国産）", "おにぎり用米", "精白米", "切り餅"], ["米なす", "業務用米茄子", "米国産牛", "わらび餅", "鶏ももチーズ焼"]),
                                  ("ねぎ（リーキを含む。）", ["白葱"], ["玉葱"])):
            self.assertEqual(self.by_name({"type": "規格基準", "name": name}, same + other)[0], same, name)

    def test_grouped_items_use_member_foods(self):
        """「その他の〜」は、辞書にある食品名で照合する。食品名が辞書に無いものは、黙って0件にせず「照合していない」と出す。"""
        for name, same, other in (("その他のきのこ類", ["ぶなしめじ", "エリンギ"], ["生しいたけ"]), ("その他の野菜", ["緑豆もやし", "れんこん水煮"], ["うどん", "キャベツ"]),
                                  ("その他のスパイス", ["黒こしょう", "シナモン"], ["食塩", "ローレル"]), ("たけのこ", ["味付メンマ"], ["ラーメンマー油"])):
            self.assertEqual(self.by_name({"type": "規格基準", "name": name}, same + other)[0], same, name)
        _, rows = match.read_db(self.cfg)
        unknown = [{"type": "規格基準", "name": "その他のなにか"}, {"type": "規格基準", "name": "その他のなにか", "aliases": ["乳化剤"]}]
        hits, _, skipped = match.match([reg("r1", unknown)], rows, self.words)
        self.assertEqual(([h["code"] for h in hits], [t for _, t in skipped]), (["A002"], unknown[:1]))   # 別名があれば、それで照合する
        for p in match.REGULATION_DIR.glob("*.json"):   # 今ある論点の影響キーは、どれも照合できる
            self.assertEqual(match.match([json.loads(p.read_text(encoding="utf-8"))], rows, self.words)[2], [], p.name)

    def test_general_food_names_hit_the_right_keys(self):
        """試験セット（一般的な原材料名と正解の影響キー）で、当たるべきものが全部当たり、違う品目に当たらない。辞書を直したときの後戻りを防ぐ。"""
        lines = (match.HERE / "testset.tsv").read_text(encoding="utf-8").splitlines()
        want = {n: sorted(filter(None, k.split("／"))) for n, _, k in (x.partition("\t") for x in lines if not x.startswith("#"))}
        self.assertEqual((len(want), len([k for k in want.values() if not k])), (450, 66))
        rows = [{"line": 0, "code": "", "material": n, "allergen": "", "source": "", "updated": ""} for n in want]
        rule = json.loads((match.REGULATION_DIR / "caa-6ffb6f3346807021.json").read_text(encoding="utf-8"))
        got = {n: [] for n in want}
        for h in match.match([rule], rows, self.words)[0]:
            got[h["material"]].append(h["target"])
        self.assertEqual({n: sorted(k) for n, k in got.items() if sorted(k) != want[n]}, {})

    def test_dictionary_has_no_dead_or_double_entries(self):
        d = json.loads(match.SYNONYMS_PATH.read_text(encoding="utf-8"))
        groups = [t for g in d["groups"] for t in set(map(match.norm, g))]
        self.assertEqual(len(groups), len(set(groups)))    # 1つの語は1つのグループだけ
        searched = set(groups) | {match.norm(w) for f in ("members", "not") for w in d["members"]} | {match.norm(w) for ws in d["members"].values() for w in ws}
        for field in ("members", "not"):
            for left, rights in d[field].items():
                self.assertEqual(len(rights), len(set(map(match.norm, rights))), left)
                if field == "not" and match.norm(left) in searched and match.norm(left) not in map(match.norm, d["members"]):
                    self.assertEqual([r for r in rights if match.norm(left) not in match.norm(r)], [], left)   # 左の字を含まない除外は効かない

    def test_flour_grades_soba_sauces_and_colors(self):
        """「小麦粉」と書かれない小麦粉の呼び名に当て、そばつゆ・トマト色素には当てない。"""
        for name, same, other in (("小麦", ["国内準強力２３", "国内中力", "国外中力", "生パスタ用粉"], ["大麦全粒粉"]),
                                  ("そば", ["石臼挽き蕎麦粉", "蕎麦用そば粉"], ["肉蕎麦つゆ", "もりそばベース", "蕎麦用だし"]),
                                  ("トマト", ["トマトピューレー"], ["かまぼこ（トマト色素）"]),
                                  ("とうがらし", ["赤唐輪切り"], ["ブラックペッパー"])):
            self.assertEqual(self.by_name({"type": "規格基準", "name": name}, same + other), (same, []), name)

    def test_local_dictionary_is_added(self):
        """商品名の辞書は、ファイルがあるときだけ足す。公開の辞書の語も残る。"""
        path = self.tmp / match.LOCAL_SYNONYMS
        self.assertEqual(match.load_words(extra=path), self.words)
        path.write_text(json.dumps({"groups": [["小麦", "試験銘柄"]], "not": {"そば": ["試験そば"]}}, ensure_ascii=False), encoding="utf-8")
        self.words = match.load_words(extra=path)
        self.assertEqual(self.by_name({"type": "規格基準", "name": "小麦"}, ["試験銘柄Ａ", "強力粉", "砂糖"])[0], ["試験銘柄Ａ", "強力粉"])
        self.assertEqual(self.by_name({"type": "規格基準", "name": "そば"}, ["そば粉", "試験そば", "焼そば"])[0], ["そば粉"])

    def test_local_dictionary_words_stay_out_of_the_log(self):
        """PC だけの辞書の語は、出力先の一覧には出し、画面（記録に残る）には件数だけを出す。公開の辞書や規制に書いてある語は隠さない。"""
        with open(self.db, "a", encoding="utf-8", newline="") as f:
            csv.writer(f).writerows([["B1", x, "", "", "", "", "", "", "z.xlsm", ""] for x in ("試験銘柄／Ａ 強力粉", "シケン銘柄２号", "国産小麦", "試験ナッツ", "試験木の実")])
        (self.tmp / match.LOCAL_SYNONYMS).write_text(json.dumps(
            {"groups": [["試験木の実", "試験ナッツ"]], "members": {"小麦": ["試験銘柄／A", "しけん銘柄", "銘柄2号", "強力粉"]}}, ensure_ascii=False), encoding="utf-8")
        d = self.tmp / "reg"
        d.mkdir()
        targets = [{"type": "規格基準", "name": "小麦"}, {"type": "アレルゲン", "name": "試験木の実", "aliases": ["試験ナッツ"]}]
        (d / "r1.json").write_text(json.dumps(reg("r1", targets, published=datetime.now(match.JST).strftime("%Y-%m-%d")), ensure_ascii=False), encoding="utf-8")
        with mock.patch.object(match, "REGULATION_DIR", d):
            out = self.run_main(match, ["--config", str(self.cfg_path), "--breakdown", "--unmatched"])[1]
        self.assertIn("   小麦 3［PC だけの辞書の語 2・強力粉 1・小麦 1］\n   試験木の実 2［試験ナッツ 1・試験木の実 1］\n", out)
        self.assertNotRegex(match.norm(out), "試験銘柄|シケン銘柄")
        listed = next(self.out.glob("要確認リスト_*.csv")).read_text(encoding="utf-8-sig")
        for word in ("試験銘柄／A", "しけん銘柄"):
            self.assertIn(word, listed)

    def test_crop_limits_list_names_and_group_allergens(self):
        wheat = {"type": "規格基準", "name": "小麦", "detail": "基準値の例"}
        names = ["強力粉", "合わせ調味料", "天ぷら粉"]
        self.assertEqual(self.by_name(wheat, names, "小麦・大豆"), (["強力粉"], [2]))   # アレルゲン欄だけの2行は数だけ
        self.assertEqual(self.by_name(wheat, names[1:]), ([], []))
        self.assertEqual(self.by_name(dict(wheat, type="アレルゲン"), names, "小麦・大豆"), (names, []))   # アレルゲンの改正は今までどおり全部

    def test_only_recent_and_relevant_regulations(self):
        d = self.tmp / "reg"
        d.mkdir()
        key = [{"type": "アレルゲン", "name": "くるみ"}]
        for r in (reg("new", key),
                  reg("old", key, published="2026-01-01"),
                  reg("low", key, relevance="低"),
                  reg("none", []),  # 影響キーが無くても、関係度 高・中 なら担当者の確認に回す
                  dict(reg("ongoing", key, published="2025-03-28"), stage="施行", effective="2025-03-28（公布の日から施行）。経過措置: 2026-12-19 まで"),  # 今日が最終日
                  dict(reg("over", key, published="2025-03-28"), stage="施行", effective="2025-03-28（公布の日から施行）。経過措置: 2026-12-18 まで"),
                  dict(reg("plan", key, published="2025-03-28"), stage="案（意見募集）", effective="2030-04-01")):  # 案は期間だけで選ぶ
            (d / f"{r['id']}.json").write_text(json.dumps(r, ensure_ascii=False), encoding="utf-8")
        self.assertEqual([r["id"] for r in match.load_regulations(60, NOW, d)], ["ongoing", "new", "none"])   # 次の期日が近い順

    def test_next_date_is_the_nearest_one_ahead(self):
        text = "2026-01-05（公布）。経過措置: 2028-03-31 まで、一部は 2027-02-01 から"
        self.assertEqual(match.next_date({"stage": "公布", "effective": text}, "2026-12-19"), "2027-02-01")
        self.assertEqual(match.next_date({"stage": "公布", "effective": text}, "2028-04-01"), "")
        self.assertEqual(match.next_date({"stage": "案（意見募集）", "effective": text}, "2026-12-19"), "")   # 案の日付は期日にしない

    def test_refuses_repo_output_and_other_divisions(self):
        bad = dict(self.cfg, out_dir=str(match.REPO / "ichiji" / "inbox"))
        self.cfg_path.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
        with self.assertRaises(SystemExit):
            match.load_config(self.cfg_path)
        bad = dict(self.cfg, division="スーパー事業")
        self.cfg_path.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
        with self.assertRaises(SystemExit):
            match.load_config(self.cfg_path)

    def test_writes_list_outside_and_prints_counts_only(self):
        d = self.tmp / "reg"
        d.mkdir()
        today = datetime.now(match.JST).strftime("%Y-%m-%d")  # main は今日の日付で選ぶので、固定の日付にすると後で落ちる
        crop = {"type": "規格基準", "name": "小麦", "detail": "基準値の例"}
        for r in (reg("r1", [{"type": "アレルゲン", "name": "くるみ", "detail": "表示の対象"}], published=today), reg("r2", [], published=today),
                  dict(reg("r3", [crop, {"type": "規格基準", "name": "その他のなにか"}], published=today), stage="公布", effective="2099-04-01")):
            (d / f"{r['id']}.json").write_text(json.dumps(r, ensure_ascii=False), encoding="utf-8")
        orig = match.REGULATION_DIR
        match.REGULATION_DIR = d
        try:
            code, out = self.run_main(match, ["--config", str(self.cfg_path), "--breakdown", "--unmatched"])
            plain = self.run_main(match, ["--config", str(self.cfg_path), "--dry-run"])[1]
            (d / "r1.json").unlink()  # 影響キーの無い規制だけでも、一覧は書く
            (d / "r3.json").unlink()
            self.cfg_path.write_text(json.dumps(dict(self.cfg, out_dir=str(self.tmp / "出力2")), ensure_ascii=False), encoding="utf-8")
            only = self.run_main(match, ["--config", str(self.cfg_path)])[1]
        finally:
            match.REGULATION_DIR = orig
        self.assertEqual(code, 0)
        self.assertIn("要確認 1 件（1 行）・商品の表示で確認する規制 1 件・アレルゲン欄だけで当たり、1行にまとめた品目 1 個・辞書に食品名が無く、照合していない品目 1 個\n", out)
        self.assertEqual(plain, out.splitlines(True)[0])   # --breakdown が無ければ件数の1行だけ
        # 内訳は、規制の見出し・影響キー・辞書の語と件数だけ。期日の決まった r3 が先
        self.assertIn("""1. 見出しr3｜公布｜次の期日 2099-04-01｜0 件（0 行）
   アレルゲン欄だけで当たり、1行にまとめた: 小麦 1 行
   照合していない: その他のなにか
2. 見出しr1｜段階なし｜次の期日 なし｜1 件（1 行）
   くるみ 1［くるみ 1］
3. 見出しr2｜段階なし｜次の期日 なし｜商品の表示で確認（影響キーなし）
""", out)
        self.assertIn("当たらなかった原材料 4 行の一覧も書きました", out)
        self.assertIn("要確認 0 件（0 行）・商品の表示で確認する規制 1 件\n", only)
        self.assertEqual(len(list((self.tmp / "出力2").glob("*.csv"))), 1)
        for secret in ("A001", "クルミ", "a.xlsm"):
            self.assertNotIn(secret, out)  # 画面・記録には実データを出さない
        files = list(self.out.glob("要確認リスト_コンビニ事業_*.csv"))
        self.assertEqual(len(files), 1)
        with open(files[0], encoding="utf-8-sig", newline="") as f:
            rows = list(csv.reader(f))
        one, group, skipped, no_key = (dict(zip(rows[0], x)) for x in rows[1:])
        self.assertEqual((one["コード"], one["影響キー"], one["内容"], one["一致した語"]), ("A001", "くるみ", "表示の対象", "くるみ"))
        self.assertEqual((skipped["影響キー"], skipped["次の期日"], skipped["一致した欄"]), ("その他のなにか", "2099-04-01", match.NOT_MATCHED_NOTE))
        self.assertEqual((group["規制ID"], group["内容"], group["一致した欄"], group["コード"]), ("r3", "基準値の例", "アレルゲン欄だけ（1 行をまとめた）", ""))
        self.assertEqual((no_key["規制ID"], no_key["影響キー"]), ("r2", match.NO_KEY_NOTE))
        self.assertEqual({len(x) for x in rows}, {len(rows[0])})
        with open(next(self.out.glob("当たらなかった原材料_コンビニ事業_*.csv")), encoding="utf-8-sig", newline="") as f:
            self.assertEqual([x[1] for x in csv.reader(f)], ["コード", "A002", "A003", "A004", "A005"])

    def daily(self, regs, db=None, *extra, enc="utf-8-sig"):
        """毎朝の実行と同じ照合。戻り値は (画面の表示, {一覧の名前: [行]})。書いた一覧は、次の回と混ざらないように読んだら消す。"""
        folder = self.tmp / "reg"
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir()
        for r in regs:
            (folder / f"{r['id']}.json").write_text(json.dumps(r, ensure_ascii=False), encoding="utf-8")
        if db:
            with open(self.db, "w", encoding=enc, newline="") as f:
                csv.writer(f).writerows([DB[0], *db])
        with mock.patch.object(match, "REGULATION_DIR", folder):
            out = self.run_main(match, ["--config", str(self.cfg_path), "--new", "--breakdown", "--unmatched", *extra])[1]
        lists = {}
        for p in sorted(self.out.glob("*.csv")):
            with open(p, encoding="utf-8-sig", newline="") as f:
                head, *rows = csv.reader(f)
            lists[p.name.split("_")[0] + ("_追加" if p.stem.endswith("_追加") else "")] = [dict(zip(head, r)) for r in rows]
            p.unlink()
        return out, lists

    def test_daily_run_lists_each_row_only_once(self):
        """毎朝の実行: 前に出した行は出し直さない（担当者が書いた確認結果を、写し直さなくてよいように）。新しい行と、中身が変わった行だけを別の一覧に書く。"""
        soon = {"stage": "公布", "effective": "2099-04-01（予定）"}
        nut = dict(reg("nut", [{"type": "アレルゲン", "name": "くるみ", "detail": "表示の対象"}]), **soon)
        label = dict(reg("label", []), **soon)
        rows = [["0012", "クルミ（刻み）", "1kg", "くるみ", "", "", "", "", "a.xlsm", "2026/01/05"], ["0034", "食塩", "1kg", "なし", "", "", "", "", "b.xlsm", "2026/01/05"]]
        want = lambda lists, name="要確認リスト_追加": [(x["規制ID"], x["コード"], x["前の一覧との違い"]) for x in lists.get(name, [])]  # noqa: E731

        out, lists = self.daily([nut, label], rows, "--dry-run")
        self.assertIn("前の一覧に無い行: 2 件（新しい 2・中身が変わった 0）\n", out)
        self.assertEqual(lists, {})                                       # 試しに流しただけでは、出したことにしない
        out, lists = self.daily([nut, label])
        self.assertIn("前の一覧に無い行: 2 件（新しい 2・中身が変わった 0）\n内訳", out)
        self.assertEqual(want(lists, "要確認リスト"), [("nut", "0012", "新しい"), ("label", "", "新しい")])   # はじめての回は全部
        self.assertEqual([x["コード"] for x in lists["当たらなかった原材料"]], ["0034"])

        out, lists = self.daily([nut, label])
        self.assertTrue(out.endswith("前の一覧に無い行: 0 件\n"), out)
        self.assertEqual(lists, {})
        excel = [["34", "食塩", "1kg", "なし", "", "", "", "", "b.xlsm", "2026/1/5"], ["12", "クルミ（刻み）", "1kg", "くるみ", "", "", "", "", "a.xlsm", "2026/1/5 0:00"]]
        reworded = dict(nut, title="見出しを直した", effective="2099-04-01 から（予定）")
        for same in ((excel, [nut, label]), (rows, [reworded, label])):   # Excel での保存し直し（先頭のゼロ・日付・文字コード・行の順）と、文章の直し
            out, lists = self.daily(same[1], same[0], enc="cp932")
            self.assertEqual((out.splitlines()[-1], lists), ("前の一覧に無い行: 0 件", {}))

        more = [*rows, ["0056", "ローストくるみ", "1kg", "くるみ", "", "", "", "", "c.xlsm", "2026/12/30"], ["0078", "砂糖", "1kg", "なし", "", "", "", "", "d.xlsm", "2026/12/30"]]
        out, lists = self.daily([nut, label], more)
        self.assertIn("原材料DB 4 行（前回 2 行）", out)
        self.assertEqual(want(lists), [("nut", "0056", "新しい")])
        self.assertEqual([x["コード"] for x in lists["当たらなかった原材料_追加"]], ["0078"])
        self.assertIn("1. 見出しnut｜公布｜次の期日 2099-04-01｜1 件（1 行）", out)
        self.assertNotIn("見出しlabel", out)                               # 変わりのない規制は、内訳にも出さない

        more[:2] = [[*r[:9], "2026/12/30"] for r in rows]                  # 規格書を取り込み直した原材料は、もう一度見る（当たらない食塩は、名前が同じなので出さない）
        _, lists = self.daily([nut, label], more)
        self.assertEqual((want(lists), len(lists)), ([("nut", "0012", "中身が変わった")], 1))
        for change in ({"effective": "2099-10-01"}, {"stage": "施行"}, {"targets": [dict(nut["targets"][0], detail="推奨から義務へ")]}):   # 期日・段階・内容が変われば、当たった行を全部もう一度
            nut.update(change)
            self.assertEqual(want(self.daily([nut, label], more)[1]), [("nut", "0012", "中身が変わった"), ("nut", "0056", "中身が変わった")], change)
        none = reg("none", [{"type": "アレルゲン", "name": "カシューナッツ"}], published=datetime.now(match.JST).strftime("%Y-%m-%d"))
        out, lists = self.daily([nut, label, none], more)                  # 1つも当たらない規制も、黙って落とさない
        self.assertEqual([x["影響キー"] for x in lists["要確認リスト_追加"]], [match.NO_HIT_NOTE])
        self.assertIn("｜0 件（0 行）", out)

    def test_daily_run_continues_from_a_manual_run(self):
        """手で全部の一覧を書いたあとの毎朝の実行は、その続きだけを書く。手では書かなかった「当たらなかった原材料」は、まだ出していないので書く。"""
        nut = reg("nut", [{"type": "アレルゲン", "name": "くるみ"}], published=datetime.now(match.JST).strftime("%Y-%m-%d"))
        self.assertEqual(len(self.daily([nut])[1]["要確認リスト"]), 1)
        with mock.patch.object(match, "REGULATION_DIR", self.tmp / "reg"):
            (self.tmp / "local.state.json").unlink()
            out = self.run_main(match, ["--config", str(self.cfg_path)])[1]
        self.assertNotIn("前の一覧", out)
        (p,) = self.out.glob("*.csv")
        self.assertIn(",新しい,,,", p.read_text(encoding="utf-8-sig"))
        p.unlink()
        _, lists = self.daily([nut])
        self.assertEqual({k: len(v) for k, v in lists.items()}, {"当たらなかった原材料_追加": 4})

    def test_daily_run_with_duplicated_materials_stays_quiet(self):
        """同じ原材料が原材料DB に2行（更新日違い）あっても、毎朝「中身が変わった」と出し続けない。"""
        nut = reg("nut", [{"type": "アレルゲン", "name": "くるみ"}], published=datetime.now(match.JST).strftime("%Y-%m-%d"))
        twice = [["0012", "クルミ", "", "くるみ", "", "", "", "", "a.xlsm", day] for day in ("2026/01/05", "2026/06/01")]
        self.assertEqual([len(self.daily([nut], twice)[1].get(k, [])) for k in ("要確認リスト", "要確認リスト_追加", "要確認リスト_追加")], [2, 0, 0])

    def test_failures_say_why_without_real_data_and_are_retried(self):
        nut = reg("nut", [{"type": "アレルゲン", "name": "くるみ"}], published=datetime.now(match.JST).strftime("%Y-%m-%d"))
        def stops(**cfg):
            self.cfg_path.write_text(json.dumps(dict(self.cfg, **cfg), ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(SystemExit) as e:
                self.daily([nut])
            self.assertNotIn(str(self.tmp), str(e.exception))              # 画面と記録に、社内の場所を出さない
            return str(e.exception)
        self.assertIn("原材料DB を開けません", stops(db_csv=str(self.tmp / "切れたドライブ" / "原材料DB.csv")))
        self.assertIn("出力先に書けません", stops(out_dir=str(self.tmp / "切れたドライブ" / "出力")))
        self.assertFalse((self.tmp / "切れたドライブ").exists())            # 無いフォルダを、上から作らない
        self.assertIn("原材料DB の列が、設定を作ったときと違います", stops(columns=dict(self.cfg["columns"], allergen=5)))
        empty = self.tmp / "空.csv"
        empty.write_text(",".join(DB[0]) + "\n", encoding="utf-8")
        self.assertIn("原材料の行がありません", stops(db_csv=str(empty)))
        self.cfg_path.write_text(json.dumps(self.cfg, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(len(self.daily([nut])[1]["要確認リスト"]), 1)       # 書けなかった行は、次の回に出る
        (self.tmp / "local.state.json").write_text("{こわれた", encoding="utf-8")
        self.assertEqual(len(self.daily([nut])[1]["要確認リスト"]), 1)       # 記録が壊れたら、はじめてと同じに全部出す
        with mock.patch.object(match, "match", side_effect=KeyError("ヒミツの原材料")):
            with mock.patch.object(sys, "argv", ["match.py", "--config", str(self.cfg_path)]):
                self.assertRegex(match.cli(), r"^\[error\] 照合が途中で止まりました（KeyError・match.py の \d+ 行目）$")

    def run_main(self, module, argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = module.main(argv)
        return code, buf.getvalue()

    def test_init_finds_db_by_wildcard_and_header(self):
        """設定を手で書かずに作る。フォルダ名は * で探し、列は見出しで決め、場所や見出しの原文は画面に出さない。"""
        folder = self.tmp / "ZZZ原材料DB"
        folder.mkdir()
        moved = [[r[8], r[1], r[3], r[0], r[9]] for r in DB]  # 列の順番が変わっても見出しで見つける
        with open(folder / "原材料DB.csv", "w", encoding="cp932", newline="") as f:
            csv.writer(f).writerows(moved)
        new = self.tmp / "new.json"
        code, out = self.run_main(match, ["--init", str(self.tmp / "*原材料DB" / "原材料DB.csv"), "--out", str(self.out), "--config", str(new)])
        self.assertEqual(code, 0)
        cfg = match.load_config(new)
        self.assertEqual(cfg["columns"], {"code": 4, "name": 2, "allergen": 3, "source": 1, "updated": 5})
        self.assertIn("原材料DB 5 行", out)
        for secret in ("ZZZ", "X社", "A001", str(self.tmp)):
            self.assertNotIn(secret, out)
        self.assertEqual([r["code"] for r in match.read_db(cfg)[1]], ["A001", "A002", "A003", "A004", "A005"])
        self.run_main(match, ["--init", str(folder / "原材料DB.csv"), "--out", str(self.out), "--config", str(new)])
        self.assertEqual(len(list(self.tmp.glob("new.*.json"))), 1)  # 作り直すと前の設定が残る

    def test_init_stops_when_unsure(self):
        def init(pattern, out):
            with self.assertRaises(SystemExit) as e:
                match.init_config(str(pattern), str(out), self.tmp / "x.json")
            return str(e.exception)
        self.assertIn("0 件", init(self.tmp / "無い*" / "原材料DB.csv", self.out))
        (self.tmp / "原材料DB2.csv").write_text("a", encoding="utf-8")
        self.assertIn("2 件", init(self.tmp / "原材料DB*.csv", self.out))
        self.assertIn("出力先", init(self.db, self.tmp / "無いフォルダ" / "出力"))
        self.assertIn("リポジトリ", init(self.db, match.REPO / "ichiji" / "出力"))
        self.assertIn("アレルゲン=見つからない", init(self.tmp / "原材料DB2.csv", self.out))
        self.assertFalse((self.tmp / "x.json").exists())

    def test_probe_prints_positions_not_values(self):
        """規格書の作り: 見出しの位置と件数だけを出し、値・ファイル名・シート名の原文は出さない。"""
        folder = self.tmp / "取り込み済み"
        folder.mkdir()
        for name in ("a.xlsm", "b.xlsm", "c.xlsm", "ヒミツ商事.xlsm"):  # 最後の1件は原材料DBに載っていない
            write_xlsx(folder / name, [
                ("ヒミツ商事 規格書", {"A1": "ヒミツ商事 御中", "B5": "原 材 料 名", "B6": "ヒミツ小麦粉", "B7": "ヒミツ食塩", "D5": "食品添加物", "D6": "ヒミツ色素"}),
                ("アレルゲン一覧", {"C3": "アレルゲン"})])
        (folder / "d.xlsx").write_bytes(b"not a zip")
        (folder / "~$a.xlsm").write_bytes(b"lock")
        (self.tmp / "退避").mkdir()
        shutil.copy(folder / "a.xlsm", self.tmp / "退避" / "a.xlsm")
        code, out = self.run_main(probe, ["--config", str(self.cfg_path)])
        self.assertEqual(code, 0)
        self.assertIn("原材料DB 5 行のうち、元の規格書が見つかった 4 行・見つからない 1 行・同じ名前が複数 1 行", out)
        self.assertIn("規格書 4 件（読めた 3・読めない 1［暗号化または古い形式 1］）、作りの型 1 種", out)
        self.assertIn("規格書 5 件", self.run_main(probe, ["--dir", str(folder)])[1])
        self.assertIn("原材料名: シート1のB5＝3件（下に値 3件・中央値2行）", out)
        self.assertIn("食品添加物: シート1のD5＝3件（下に値 3件・中央値1行）", out)
        self.assertIn("アレルゲン: シート2のC3＝3件（下に値 0件・中央値0行）", out)
        self.assertIn("［＊規格書｜アレルゲン一覧］", out)
        for secret in ("ヒミツ", "色素", "小麦", "食塩", "xlsm", str(self.tmp)):
            self.assertNotIn(secret, out)


if __name__ == "__main__":
    unittest.main()
