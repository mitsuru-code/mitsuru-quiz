"""規制改正の影響チェック（照合、ichiji/impact/match.py）の試験。実データは使わず、作り物の原材料DBで確かめる。"""
import csv
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "impact"))
import match  # noqa: E402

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


class ImpactTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.db = self.tmp / "原材料DB.csv"
        with open(self.db, "w", encoding="utf-8-sig", newline="") as f:
            csv.writer(f).writerows(DB)
        self.out = self.tmp / "出力"
        self.cfg = {"division": "コンビニ事業", "db_csv": str(self.db), "out_dir": str(self.out),
                    "columns": {"code": 1, "name": 2, "allergen": 4, "source": 9, "updated": 10}}
        self.cfg_path = self.tmp / "local.json"
        self.cfg_path.write_text(json.dumps(self.cfg, ensure_ascii=False), encoding="utf-8")
        self.syn = match.load_synonyms()

    def hits(self, targets):
        _, rows = match.read_db(self.cfg)
        return match.match([reg("r1", targets)], rows, self.syn)

    def test_normalizes_kana_width_and_synonyms(self):
        codes = lambda h: sorted({x["code"] for x in h})  # noqa: E731
        self.assertEqual(codes(self.hits([{"type": "アレルゲン", "name": "くるみ"}])), ["A001"])      # ひらがな・カタカナ
        self.assertEqual(codes(self.hits([{"type": "添加物", "name": "酸化チタン"}])), ["A004"])     # 別名の辞書
        self.assertEqual(codes(self.hits([{"type": "その他", "name": "soba"}])), ["A005"])          # 全角・半角と大文字
        self.assertEqual(codes(self.hits([{"type": "アレルゲン", "name": "卵"}])), ["A003"])        # 1文字はアレルゲン欄の区切りで一致

    def test_one_char_does_not_match_inside_words(self):
        codes = sorted({x["code"] for x in self.hits([{"type": "アレルゲン", "name": "乳"}])})
        self.assertEqual(codes, ["A003"])  # 「乳化剤」（A002）には当てない

    def test_only_recent_and_relevant_regulations(self):
        d = self.tmp / "reg"
        d.mkdir()
        for r in (reg("new", [{"type": "アレルゲン", "name": "くるみ"}]),
                  reg("old", [{"type": "アレルゲン", "name": "くるみ"}], published="2026-01-01"),
                  reg("low", [{"type": "アレルゲン", "name": "くるみ"}], relevance="低"),
                  reg("none", [])):
            (d / f"{r['id']}.json").write_text(json.dumps(r, ensure_ascii=False), encoding="utf-8")
        self.assertEqual([r["id"] for r in match.load_regulations(60, NOW, d)], ["new"])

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
        (d / "r1.json").write_text(json.dumps(reg("r1", [{"type": "アレルゲン", "name": "くるみ"}]), ensure_ascii=False), encoding="utf-8")
        orig = match.REGULATION_DIR
        match.REGULATION_DIR = d
        try:
            buf = io.StringIO()
            with redirect_stdout(buf):
                self.assertEqual(match.main(["--config", str(self.cfg_path)]), 0)
        finally:
            match.REGULATION_DIR = orig
        out = buf.getvalue()
        self.assertIn("要確認 1 件", out)
        for secret in ("A001", "クルミ", "a.xlsm"):
            self.assertNotIn(secret, out)  # 画面・記録には実データを出さない
        files = list(self.out.glob("要確認リスト_コンビニ事業_*.csv"))
        self.assertEqual(len(files), 1)
        rows = list(csv.reader(open(files[0], encoding="utf-8-sig")))
        self.assertEqual(rows[1][7], "A001")


if __name__ == "__main__":
    unittest.main()
