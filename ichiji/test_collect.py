"""一次情報コレクターのオフライン試験。python -m unittest ichiji/test_collect.py で実行。

見出しは 2026-12-05 に各フィードで実際に配信されていたものを使用（分類の試験セットを兼ねる）。
"""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import urllib.error
from argparse import Namespace
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import collect  # noqa: E402


_SAVED_DRIVE = None


def setUpModule():
    """PC で ICHIJI_DRIVE_DIR が設定されたまま試験を流しても、本物のドライブに書き込まないように外しておく。"""
    global _SAVED_DRIVE
    _SAVED_DRIVE = os.environ.pop("ICHIJI_DRIVE_DIR", None)


def tearDownModule():
    if _SAVED_DRIVE is not None:
        os.environ["ICHIJI_DRIVE_DIR"] = _SAVED_DRIVE

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=collect.JST)

RSS1_SJIS = """<?xml version="1.0" encoding="Shift_JIS"?>
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns="http://purl.org/rss/1.0/" xmlns:dc="http://purl.org/dc/elements/1.1/">
<channel rdf:about="https://www.kantei.go.jp/"><title>首相官邸</title></channel>
<item rdf:about="https://www.kantei.go.jp/jp/news/1"><title>閣議の概要について</title><link>https://www.kantei.go.jp/jp/news/1</link><dc:date>2026-12-04T18:00:00+09:00</dc:date></item>
<item rdf:about="https://www.kantei.go.jp/jp/news/2"><title>食品表示法の一部を改正する法律案を閣議決定</title><link>https://www.kantei.go.jp/jp/news/2?utm_source=rss</link><dc:date>2026-12-04T10:00:00+09:00</dc:date></item>
<item rdf:about="https://www.kantei.go.jp/jp/news/3"><title>一般競争入札の公告（庁舎清掃業務）</title><link>https://www.kantei.go.jp/jp/news/3</link><dc:date>2026-12-04T09:00:00+09:00</dc:date></item>
</rdf:RDF>""".encode("cp932")

RSS2 = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>農林水産省</title>
<item><title>宮崎県における高病原性鳥インフルエンザの疑似患畜の確認（国内7例目）</title><link>https://www.maff.go.jp/j/press/a.html</link><pubDate>Fri, 04 Dec 2026 22:00:00 GMT</pubDate><description>&lt;p&gt;防疫措置を開始&lt;/p&gt;</description></item>
<item><title>令和8年 農業構造動態調査結果</title><link>https://www.maff.go.jp/j/press/b.html</link><pubDate>Thu, 03 Dec 2026 05:00:00 GMT</pubDate></item>
<item><title>とても古いお知らせ</title><link>https://www.maff.go.jp/j/press/old.html</link><pubDate>Mon, 01 Jan 2024 00:00:00 GMT</pubDate></item>
</channel></rss>""".encode("utf-8")

TDNET = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>TDnet</title>
<item><title>サンプル食品:業績予想の修正に関するお知らせ</title><link>https://www.release.tdnet.info/inbs/140120261205000001.pdf</link><pubDate>Sat, 05 Dec 2026 15:00:00 +0900</pubDate></item>
<item><title>サンプル製麺:新商品発売に関するお知らせ</title><link>https://www.release.tdnet.info/inbs/140120261205000002.pdf</link><pubDate>Sat, 05 Dec 2026 15:10:00 +0900</pubDate></item>
<item><title>サンプル商事:株式会社〇〇の株式取得（子会社化）に関するお知らせ</title><link>https://www.release.tdnet.info/inbs/140120261205000003.pdf</link><pubDate>Sat, 05 Dec 2026 15:20:00 +0900</pubDate></item>
<item><title>サンプル:Notice of something</title><link>https://www.release.tdnet.info/inbs/140120261205000004.pdf</link><pubDate>Sat, 05 Dec 2026 15:30:00 +0900</pubDate></item>
</channel></rss>""".encode("utf-8")

ATOM = """<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"><title>経済産業省</title>
<entry><title>令和8年度物流パートナーシップ優良事業者を募集します</title><link rel="alternate" href="https://www.meti.go.jp/press/1.html"/><updated>2026-12-01T05:00:00Z</updated><summary>持続可能な物流体系の構築に関し…</summary></entry>
</feed>""".encode("utf-8")

PRTIMES = """<?xml version="1.0" encoding="UTF-8"?>
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns="http://purl.org/rss/1.0/" xmlns:dc="http://purl.org/dc/elements/1.1/">
<item rdf:about="https://prtimes.jp/main/html/rd/p/1.html"><title>冬季限定「濃厚味噌つけ麺」を12月10日より新発売</title><link>https://prtimes.jp/main/html/rd/p/1.html</link><dc:date>2026-12-05T10:00:00+09:00</dc:date></item>
<item rdf:about="https://prtimes.jp/main/html/rd/p/2.html"><title>代表インタビュー記事公開のお知らせ</title><link>https://prtimes.jp/main/html/rd/p/2.html</link><dc:date>2026-12-05T09:00:00+09:00</dc:date></item>
</rdf:RDF>""".encode("utf-8")

CAA = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>消費者庁</title>
<item><title>消費生活用製品の重大製品事故:リチウムイオン電池内蔵の充電器（火災）</title><link>https://www.caa.go.jp/notice/1</link><pubDate>Fri, 04 Dec 2026 16:21:11 +0900</pubDate></item>
<item><title>堀井長官記者会見要旨(12月3日)</title><link>https://www.caa.go.jp/notice/2</link><pubDate>Fri, 04 Dec 2026 16:00:00 +0900</pubDate></item>
</channel></rss>""".encode("utf-8")

FEEDS = {"caa": CAA, "kantei": RSS1_SJIS, "maff": RSS2, "tdnet": TDNET, "meti": ATOM, "prtimes": PRTIMES}


# RSSの無いサイトの一覧ページ（構成の違う3種。実際のページ構成は未確認のため、よくある形を網羅）
HTML_LI = """<html><head><meta charset="utf-8"></head><body>
<nav><a href="/index.html">トップ</a><a href="/data/index.html">統計データ</a></nav>
<div class="news"><ul>
<li><span class="date">2026年12月5日</span><a href="/data/cpi/sokuhou/tsuki/index-z.html">消費者物価指数（全国）2026年10月分</a></li>
<li><span>令和8年12月2日</span> <a href="data/roudou/sokuhou/tsuki/index.html">労働力調査（基本集計）2026年10月分</a></li>
<li>2026.11.28 <a href="https://www.stat.go.jp/data/kakei/sokuhou/tsuki/index.html">家計調査報告（二人以上の世帯）</a></li>
</ul></div>
<footer><a href="/privacy.html">プライバシーポリシー（2026年4月1日改定）</a></footer>
</body></html>""".encode("utf-8")

HTML_DL = """<html><head><meta http-equiv="Content-Type" content="text/html; charset=Shift_JIS"></head><body>
<dl class="info">
<dt>2026年12月4日</dt><dd><a href="/fsc/1204.html">鳥インフルエンザに関する情報を更新しました</a></dd>
<dt>R8.12.3</dt><dd>食品健康影響評価の結果の通知について <a href="/fsc/1203.pdf">PDF</a></dd>
</dl></body></html>""".encode("cp932")

HTML_TABLE = """<html><body><table>
<tr><td>12月5日</td><td><a href="/houdou/pressrelease/2026/dec/261205.html">株式会社○○に対する排除措置命令について</a></td></tr>
<tr><td>12月1日</td><td><a href="/houdou/pressrelease/2026/dec/261201.html">企業結合審査の結果について（令和8年度事例）</a></td></tr>
<tr><td colspan="2"><a href="/houdou/pressrelease/2026/nov/index.html">11月の報道発表</a></td></tr>
</table></body></html>""".encode("utf-8")


class CollectorTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        cfg = json.loads(collect.CONFIG_PATH.read_text(encoding="utf-8"))
        cfg["sources"] = [s for s in cfg["sources"] if s["key"] in FEEDS] + [
            {"key": "broken", "name": "壊れた情報源", "kind": "政府", "url": "https://example.invalid/x.xml", "default_category": "policy"}
        ]
        for src in cfg["sources"]:  # 流れの試験は RSS の見本で行う（経産省は本番では HTML 型、TDnet は日付指定の一覧も読む）
            if src["key"] == "meti":
                for k in ("type", "alt_urls", "link_include", "how"):
                    src.pop(k, None)
                src["url"] = "https://www.meti.go.jp/test-atom.xml"
            src.pop("extra_urls", None)
        cfg["trivia"].update(sources=["maff"], always={})  # 上で外した情報源を指したままにしない
        self.urls = {s["url"]: FEEDS.get(s["key"]) for s in cfg["sources"]}
        (self.tmp / "config.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
        self.orig = {k: getattr(collect, k) for k in ("CONFIG_PATH", "DATA_DIR", "STATE_PATH", "LATEST_PATH", "DIGEST_PATH", "DEBUG_DIR", "INBOX_DIR",
                                                    "REGULATION_DIR", "REGULATION_EXTRA")}
        collect.DEBUG_DIR = self.tmp / "debug"
        collect.CONFIG_PATH = self.tmp / "config.json"
        collect.DATA_DIR = self.tmp / "data"
        collect.STATE_PATH = self.tmp / "state.json"
        collect.LATEST_PATH = self.tmp / "latest.json"
        collect.DIGEST_PATH = self.tmp / "digest.md"
        collect.INBOX_DIR = self.tmp / "inbox"
        collect.REGULATION_DIR = self.tmp / "regulation"
        collect.REGULATION_EXTRA = self.tmp / "regulation_extra.json"

    def tearDown(self):
        for k, v in self.orig.items():
            setattr(collect, k, v)
        shutil.rmtree(self.tmp)

    def fetch(self, url):
        body = self.urls.get(url)
        if body is None:
            raise OSError("connection refused")
        return body

    def args(self, **kw):
        return Namespace(**{"category": None, "force": True, "dry_run": False, "llm": False,
                            "import_file": None, "review": False, "apply_review": None, **kw})

    def load(self, cat):
        return {it["title"]: it for it in json.loads((self.tmp / "data" / f"{cat}.json").read_text(encoding="utf-8"))["items"]}

    def test_parse_formats_and_sjis(self):
        items = collect.parse_feed(RSS1_SJIS)
        self.assertEqual(len(items), 3)
        self.assertEqual(items[1]["title"], "食品表示法の一部を改正する法律案を閣議決定")
        self.assertEqual(items[1]["link"], "https://www.kantei.go.jp/jp/news/2")  # utm除去
        self.assertEqual(items[0]["published"], "2026-12-04T18:00:00+09:00")
        atom = collect.parse_feed(ATOM)
        self.assertEqual(atom[0]["link"], "https://www.meti.go.jp/press/1.html")
        self.assertEqual(atom[0]["published"], "2026-12-01T14:00:00+09:00")
        rss2 = collect.parse_feed(RSS2)
        self.assertEqual(rss2[0]["summary"], "防疫措置を開始")
        self.assertEqual(rss2[0]["published"], "2026-12-05T07:00:00+09:00")

    def test_full_run_classification(self):
        self.assertEqual(collect.run(self.args(), fetch=self.fetch, now=NOW), 0)
        policy, safety, corp, prod, stats = (self.load(c) for c in ("policy", "safety", "corporate", "product", "stats"))

        law = policy["食品表示法の一部を改正する法律案を閣議決定"]
        self.assertTrue(law["important"])
        self.assertIn("閣議決定", law["important_reasons"])
        self.assertIn("閣議の概要について", policy)
        self.assertNotIn("一般競争入札の公告（庁舎清掃業務）", policy)  # 除外語

        self.assertTrue(safety["消費生活用製品の重大製品事故:リチウムイオン電池内蔵の充電器（火災）"]["important"])
        self.assertIn("堀井長官記者会見要旨(12月3日)", policy | safety)
        bird = safety["宮崎県における高病原性鳥インフルエンザの疑似患畜の確認（国内7例目）"]
        self.assertTrue(bird["important"])
        self.assertIn("令和8年 農業構造動態調査結果", stats)
        self.assertNotIn("とても古いお知らせ", stats | policy)  # 保存期間外

        self.assertTrue(corp["サンプル食品:業績予想の修正に関するお知らせ"]["important"])
        self.assertIn("サンプル商事:株式会社〇〇の株式取得（子会社化）に関するお知らせ", corp)
        self.assertIn("サンプル製麺:新商品発売に関するお知らせ", prod)  # TDnet発でも新商品へ
        self.assertNotIn("サンプル:Notice of something", corp)  # キーワード必須の情報源

        self.assertIn("冬季限定「濃厚味噌つけ麺」を12月10日より新発売", prod)
        self.assertNotIn("代表インタビュー記事公開のお知らせ", prod)

        latest = json.loads((self.tmp / "latest.json").read_text(encoding="utf-8"))
        self.assertFalse(latest["sources"]["broken"]["ok"])  # 失敗しても他は保存
        self.assertTrue(latest["sources"]["kantei"]["ok"])
        self.assertEqual(sum(latest["new_counts"].values()), len(latest["new_items"]))
        digest = (self.tmp / "digest.md").read_text(encoding="utf-8")
        self.assertIn("⭐", digest)
        self.assertIn("## 政策・法令", digest)

    def test_second_run_no_duplicates_and_interval(self):
        collect.run(self.args(), fetch=self.fetch, now=NOW)
        first = {c: len(self.load(c)) for c in ("policy", "safety", "corporate", "product", "stats")}
        # 30分後: 間隔内なので何も取りに行かない
        calls = []
        collect.run(self.args(force=False), fetch=lambda u: calls.append(u) or self.fetch(u),
                    now=NOW.replace(minute=30))
        self.assertEqual(calls, ["https://example.invalid/x.xml"])  # 失敗した情報源だけ毎回再試行
        # 7時間後: 全分類が期限切れ。同じフィードなので新着0
        collect.run(self.args(force=False), fetch=self.fetch, now=NOW.replace(hour=19))
        again = {c: len(self.load(c)) for c in first}
        self.assertEqual(first, again)
        latest = json.loads((self.tmp / "latest.json").read_text(encoding="utf-8"))
        self.assertEqual(latest["new_items"], [])

    def test_hourly_only_fetches_due_categories(self):
        collect.run(self.args(), fetch=self.fetch, now=NOW)
        calls = []
        collect.run(self.args(force=False), fetch=lambda u: calls.append(u) or self.fetch(u),
                    now=NOW.replace(hour=13))
        cfg = json.loads(collect.CONFIG_PATH.read_text(encoding="utf-8"))
        cats = {s["default_category"] for s in cfg["sources"] if s["url"] in calls and s["key"] != "broken"}
        self.assertEqual(cats, {"corporate", "safety"})  # 毎時の2分類だけ

    def test_digest_copied_to_drive_when_set(self):
        import os
        drive = self.tmp / "連携"
        os.environ["ICHIJI_DRIVE_DIR"] = str(drive)
        try:
            collect.run(self.args(), fetch=self.fetch, now=NOW)
        finally:
            del os.environ["ICHIJI_DRIVE_DIR"]
        copied = (drive / "ダイジェスト" / "一次情報ダイジェスト.md").read_text(encoding="utf-8")
        self.assertEqual(copied, (self.tmp / "digest.md").read_text(encoding="utf-8"))
        # 検索UI用のデータベース（1行1記事のJSON）が分類ごとにでき、件数が data/*.json と一致する
        for k in collect.CATEGORIES:
            lines = (drive / "データベース" / f"一次情報DB-{k}.txt").read_text(encoding="utf-8").splitlines()
            rows = [json.loads(x) for x in lines]
            self.assertEqual(len(rows), len(self.load(k)))
            for r in rows:
                self.assertEqual(r["category"], k)
                self.assertTrue(r["title"] and r["link"].startswith("http"))

    def test_watch_keywords_make_important(self):
        cfg = json.loads(collect.CONFIG_PATH.read_text(encoding="utf-8"))
        cfg["watch_keywords"] = ["農業構造動態調査"]
        collect.CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
        collect.run(self.args(), fetch=self.fetch, now=NOW)
        it = self.load("stats")["令和8年 農業構造動態調査結果"]
        self.assertTrue(it["important"])
        self.assertIn("注目:農業構造動態調査", it["important_reasons"])

    def test_validate_real_config_and_errors(self):
        cfg = json.loads(self.orig["CONFIG_PATH"].read_text(encoding="utf-8"))
        self.assertEqual(collect.validate(cfg), [])  # 同梱の設定は誤りなし
        bad = json.loads(json.dumps(cfg))
        bad["sources"].append(dict(bad["sources"][0]))                       # key 重複
        bad["sources"].append({"key": "x", "name": "x", "kind": "政府", "url": "ftp://x",
                               "default_category": "sports", "type": "browser"})  # url・分類・how
        bad["sources"].append({"key": "y", "name": "y", "kind": "企業発表", "url": "https://example.com/y.xml",
                               "default_category": "trend", "title_include": "("})  # 正規表現の誤り
        bad["sources"].append({"key": "z", "name": "z", "kind": "大学", "url": "https://example.com/z.xml",
                               "default_category": "science", "title_strip": "[", "title_min": "3",
                               "link_reused": "true"})
        bad["watch_keywords"] = [""]
        bad["review_rules"] = "迷うものはそのまま"
        errs = "\n".join(collect.validate(bad))
        for word in ("重複", "http(s)", "sports", "how", "watch_keywords", "review_rules", "title_include", "title_strip", "title_min", "link_reused"):
            self.assertIn(word, errs)

    def test_dry_run_writes_nothing(self):
        collect.run(self.args(dry_run=True), fetch=self.fetch, now=NOW)
        self.assertFalse((self.tmp / "data").exists())
        self.assertFalse((self.tmp / "state.json").exists())

    def test_all_fail_returns_error(self):
        self.assertEqual(collect.run(self.args(), fetch=lambda u: (_ for _ in ()).throw(OSError("x")), now=NOW), 1)
        self.assertFalse((self.tmp / "state.json").exists())

    def test_llm_reclassifies_only_fallback_items(self):
        """anthropic SDK を偽物に差し替え、規則で決まらなかった見出しだけが送られることを確認する。"""
        import os
        import types
        sent = {}

        class FakeMessages:
            def create(self, **kw):
                sent.update(kw)
                prompt = kw["messages"][0]["content"]
                lines = [l for l in prompt.splitlines() if l[:1].isdigit()]
                results = [{"i": int(l.split(":")[0]), "category": "other", "important": False} for l in lines]
                block = types.SimpleNamespace(type="text", text=json.dumps({"results": results}))
                return types.SimpleNamespace(stop_reason="end_turn", content=[block])

        fake = types.ModuleType("anthropic")
        fake.Anthropic = lambda: types.SimpleNamespace(messages=FakeMessages())
        fake.APIStatusError = type("APIStatusError", (Exception,), {})
        fake.APIConnectionError = type("APIConnectionError", (Exception,), {})
        sys.modules["anthropic"] = fake
        os.environ["ANTHROPIC_API_KEY"] = "dummy"
        try:
            collect.run(self.args(llm=True), fetch=self.fetch, now=NOW)
        finally:
            del sys.modules["anthropic"]
            del os.environ["ANTHROPIC_API_KEY"]
        self.assertEqual(sent["model"], "claude-haiku-5-5")
        prompt = sent["messages"][0]["content"]
        self.assertIn("令和8年度物流パートナーシップ優良事業者を募集します", prompt)  # 規則で決まらない
        self.assertNotIn("閣議決定", prompt.split("見出し:")[1])  # 規則で決まったものは送らない
        self.assertNotIn("令和8年度物流パートナーシップ優良事業者を募集します", self.load("policy"))  # other→除外

    def test_gemini_provider_when_key_present(self):
        """GEMINI_API_KEY があれば Gemini を使う。google-genai を偽物に差し替えて確認。"""
        import os
        import types
        sent = {}

        class Models:
            def generate_content(self, **kw):
                sent.update(kw)
                lines = [l for l in kw["contents"].splitlines() if l[:1].isdigit()]
                res = [{"i": int(l.split(":")[0]), "category": "policy", "important": True} for l in lines]
                return types.SimpleNamespace(text=json.dumps({"results": res}))

        genai = types.ModuleType("google.genai")
        genai.Client = lambda: types.SimpleNamespace(models=Models())
        gtypes = types.ModuleType("google.genai.types")
        gtypes.GenerateContentConfig = lambda **kw: kw
        gtypes.ThinkingConfig = lambda **kw: kw
        genai.types = gtypes
        google = types.ModuleType("google")
        google.genai = genai
        saved = {k: sys.modules.get(k) for k in ("google", "google.genai", "google.genai.types")}
        sys.modules.update({"google": google, "google.genai": genai, "google.genai.types": gtypes})
        os.environ["GEMINI_API_KEY"] = "dummy"
        try:
            collect.run(self.args(llm=True), fetch=self.fetch, now=NOW)
        finally:
            for k, v in saved.items():
                if v is None:
                    sys.modules.pop(k, None)
                else:
                    sys.modules[k] = v
            del os.environ["GEMINI_API_KEY"]
        self.assertEqual(sent["model"], "gemini-3.8-flash")
        self.assertEqual(sent["config"]["response_mime_type"], "application/json")
        it = self.load("policy")["令和8年度物流パートナーシップ優良事業者を募集します"]
        self.assertEqual(it["decided_by"], "llm:gemini")
        self.assertTrue(it["important"])

    def test_browser_sources_skipped_by_rss_and_imported(self):
        cfg = json.loads(collect.CONFIG_PATH.read_text(encoding="utf-8"))
        cfg["sources"].append({"key": "stat", "name": "総務省統計局", "kind": "政府", "type": "browser",
                               "url": "https://www.stat.go.jp/", "default_category": "stats"})
        collect.CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
        calls = []
        collect.run(self.args(), fetch=lambda u: calls.append(u) or self.fetch(u), now=NOW)
        self.assertNotIn("https://www.stat.go.jp/", calls)  # RSS取得の対象外

        inbox = self.tmp / "browser.json"
        inbox.write_text(json.dumps([
            {"source_key": "stat", "title": "2025年基準 消費者物価指数 全国 2026年（令和8年）10月分",
             "link": "https://www.stat.go.jp/data/cpi/sokuhou/tsuki/index-z.html", "published": "2026-11-20"},
            {"source_key": "nope", "title": "x", "link": "https://example.com"},
            {"source_key": "stat", "title": "", "link": "https://www.stat.go.jp/a"},
        ], ensure_ascii=False), encoding="utf-8")
        self.assertEqual(collect.run(self.args(import_file=str(inbox)), now=NOW), 0)
        cpi = self.load("stats")["2025年基準 消費者物価指数 全国 2026年（令和8年）10月分"]
        self.assertEqual(cpi["published"], "2026-11-20T00:00:00+09:00")
        self.assertEqual(cpi["decided_by"], "rule")
        # 同じファイルをもう一度取り込んでも増えない
        collect.run(self.args(import_file=str(inbox)), now=NOW)
        self.assertEqual(len([t for t in self.load("stats") if "消費者物価指数" in t]), 1)

    def test_html_list_pages(self):
        li = collect.parse_html_list(HTML_LI, "https://www.stat.go.jp/", NOW)
        self.assertEqual([x["title"] for x in li], ["消費者物価指数（全国）2026年10月分", "労働力調査（基本集計）2026年10月分",
                                                  "家計調査報告（二人以上の世帯）"])  # メニュー・フッターは拾わない
        self.assertEqual([x["published"][:10] for x in li], ["2026-12-05", "2026-12-02", "2026-11-28"])
        self.assertEqual(li[1]["link"], "https://www.stat.go.jp/data/roudou/sokuhou/tsuki/index.html")
        dl = collect.parse_html_list(HTML_DL, "https://www.fsc.go.jp/", NOW)
        self.assertEqual([(x["title"], x["published"][:10]) for x in dl],
                         [("鳥インフルエンザに関する情報を更新しました", "2026-12-04"),
                          ("食品健康影響評価の結果の通知について", "2026-12-03")])  # Shift_JIS・dt→dd・「PDF」リンク
        tb = collect.parse_html_list(HTML_TABLE, "https://www.jftc.go.jp/houdou/pressrelease/index.html", NOW)
        self.assertEqual(len(tb), 2)
        self.assertEqual(tb[0]["published"][:10], "2026-12-05")
        jan = collect.parse_html_list(HTML_TABLE, "https://www.jftc.go.jp/", NOW.replace(month=1, day=10))
        self.assertTrue(jan[0]["published"].startswith("2025-12-05"))  # 年の無い日付は前年として読む
        self.assertEqual(collect.parse_html_list(b"<html><body><a href='/a'>top page</a></body></html>", "https://x.jp/", NOW), [])
        future = ("<ul><li>12月20日（金）締切 <a href='/monitor'>食品安全モニターを募集しています</a></li>"
                  "<li>2027年1月29日 <a href='/meeting'>専門調査会の開催について</a></li>"
                  "<li>2026年12月4日 <a href='/news1'>鳥インフルエンザに関する情報を更新しました</a></li></ul>")
        self.assertEqual([x["link"] for x in collect.parse_html_list(future, "https://www.fsc.go.jp/", NOW)],
                         ["https://www.fsc.go.jp/news1"])  # 締切日など発表日でない未来の日付は記事にしない

    def test_short_names_are_titles_when_title_min_is_lowered(self):
        # e-Stat の新着は「日付・新着／更新・府省・統計名のリンク」が1行に並ぶ。名前が5文字以下の統計は、名前が消えて「新着 総務省」になっていた
        url = "https://www.e-stat.go.jp/whats-new"
        self.urls[url] = "<ul>" + "".join(
            f"<li>2026年12月4日 {row} <a href='/stat-search/files?toukei={n}'>{name}</a></li>" for n, (row, name) in enumerate([
                ("新着 総務省", "家計調査"), ("新着 厚生労働省", "生命表"), ("更新 農林水産省", "農林水産物輸出入統計"),
                ("統計の利用案内を更新しました", "詳細")])) + "</ul>"
        cfg = json.loads(collect.CONFIG_PATH.read_text(encoding="utf-8"))
        cfg["sources"] = [{"key": "estat", "name": "e-Stat 新着統計", "kind": "政府", "type": "html", "url": url,
                           "default_category": "stats", "how": "新着", "title_min": 3}]
        collect.CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
        collect.run(self.args(), fetch=self.fetch, now=NOW)
        self.assertEqual(set(self.load("stats")), {"家計調査", "生命表", "農林水産物輸出入統計", "統計の利用案内を更新しました"})

    def test_time_datetime_inherited_by_nested_links(self):
        # 統計局トップの形（2026-12-06 の実ページの写しから）: li > time[datetime] + div > div > a
        html = ("<ul><li class='box'><time datetime='2026-12-01'>12月1日</time><div class='desc'>"
                "<div><a href='/data/kokusei/2025/kekka.html'><span>令和7年国勢調査 小地域集計 結果</span></a></div>"
                "<div><a href='/data/roudou/sokuhou/tsuki/index.html'><span>労働力調査（基本集計）2026年（令和8年）10月分</span></a></div>"
                "</div></li><li class='box'><time datetime='2026-11-27'>11月27日</time><div class='desc'>"
                "<div><a href='/data/cpi/sokuhou/tsuki/index-t.html'><span>消費者物価指数（東京都区部）11月分中旬速報値</span></a></div>"
                "</div></li></ul><p><a href='/menu.html'>統計データを探すメニュー</a></p>")
        xs = collect.parse_html_list(html, "https://www.stat.go.jp/", NOW)
        self.assertEqual([(x["published"][:10], x["link"]) for x in xs],
                         [("2026-12-01", "https://www.stat.go.jp/data/kokusei/2025/kekka.html"),
                          ("2026-12-01", "https://www.stat.go.jp/data/roudou/sokuhou/tsuki/index.html"),
                          ("2026-11-27", "https://www.stat.go.jp/data/cpi/sokuhou/tsuki/index-t.html")])  # メニューは拾わない

    def test_link_include_cleans_stored_items(self):
        cfg = json.loads(collect.CONFIG_PATH.read_text(encoding="utf-8"))
        cfg["sources"].append({"key": "estat", "name": "e-Stat 新着統計", "kind": "政府", "type": "html",
                               "url": "https://www.e-stat.go.jp/whats-new", "link_include": "e-stat\\.go\\.jp/stat-search",
                               "default_category": "stats", "how": "新着"})
        collect.CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
        self.urls["https://www.e-stat.go.jp/whats-new"] = (
            "<table><tr><td>2026年12月4日</td><td><a href='https://www.e-stat.go.jp/stat-search/files?toukei=1'>農林水産物輸出入統計</a></td>"
            "<td><a href='http://www.maff.go.jp/j/tokei/'>新着 農林水産省 農林水産物輸出入統計</a></td></tr></table>")
        collect.DATA_DIR.mkdir(parents=True, exist_ok=True)
        old = {"id": "estat-old", "title": "新着 農林水産省 古い統計", "link": "http://www.maff.go.jp/old",
               "published": NOW.isoformat(timespec="seconds"), "category": "stats"}
        (collect.DATA_DIR / "stats.json").write_text(json.dumps({"items": [old]}, ensure_ascii=False), encoding="utf-8")
        collect.run(self.args(), fetch=self.fetch, now=NOW)
        links = [x["link"] for x in json.loads((collect.DATA_DIR / "stats.json").read_text(encoding="utf-8"))["items"]]
        self.assertIn("https://www.e-stat.go.jp/stat-search/files?toukei=1", links)
        self.assertNotIn("http://www.maff.go.jp/j/tokei/", links)  # 条件に合わない2つ目のリンクは拾わない
        self.assertNotIn("http://www.maff.go.jp/old", links)  # 保存済みの合わない記事も外れる

    @staticmethod
    def fix_words(cfg):
        """言葉の一覧を試験用に固定する。config.json の言葉はいつ変えてもよく、変えただけで試験が落ちて収集が全部止まるのを防ぐ。"""
        words = {"trend": (["トレンドカラー", "今年の一皿"], ["トレンド予測"]), "product": (["新発売"], []), "corporate": (["業績予想", "代表取締役"], [])}
        for key, cat in cfg["categories"].items():
            cat["keywords"], cat["important_keywords"] = words.get(key, ([], []))
        cfg["exclude_keywords"] = cfg["watch_keywords"] = []
        return cfg

    def add_trend_source(self, rows, **kw):
        cfg = self.fix_words(json.loads(collect.CONFIG_PATH.read_text(encoding="utf-8")))
        cfg["sources"].append({"key": "trendlab", "name": "流行の調査元", "kind": "企業発表",
                               "url": "https://example.com/t.xml", "default_category": "trend", **kw})
        collect.CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
        self.urls["https://example.com/t.xml"] = (
            '<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>' + "".join(
                f"<item><title>{t}</title><link>https://example.com/{i}</link><description>{d}</description>"
                "<pubDate>Fri, 04 Dec 2026 10:00:00 +0900</pubDate></item>" for i, (t, d) in enumerate(rows))
            + "</channel></rss>").encode("utf-8")

    def test_title_include_takes_only_matching_titles(self):
        ads = [(f"新店オープンのお知らせ その{i}", "トレンドの店") for i in range(45)]  # 要約の語では採らない
        self.add_trend_source(ads + [("2027年の色発表", ""), ("この冬のトレンド予測を発表", "")], title_include="トレンド|年の色")
        collect.run(self.args(), fetch=self.fetch, now=NOW)
        got = {t: x for t, x in self.load("trend").items() if x["source"] == "流行の調査元"}
        self.assertEqual(set(got), {"2027年の色発表", "この冬のトレンド予測を発表"})  # 41件目より後でも、条件に合えば採る
        self.assertTrue(got["この冬のトレンド予測を発表"]["important"])
        st = json.loads(collect.LATEST_PATH.read_text(encoding="utf-8"))["sources"]["trendlab"]
        self.assertEqual((st["fetched"], st["new"], st["skipped"]), (2, 2, 45))

    def test_title_include_keeps_default_category(self):
        rows = [("2026年のトレンドを発表", "代表取締役のコメント。業績予想の修正と新発売の商品")]
        self.add_trend_source(rows, title_include="トレンド")
        collect.run(self.args(), fetch=self.fetch, now=NOW)
        self.assertEqual(self.load("trend")["2026年のトレンドを発表"]["decided_by"], "rule")  # 見直し対象にもしない
        self.assertNotIn("2026年のトレンドを発表", {**self.load("corporate"), **self.load("product")})

    def test_title_strip_and_feed_link_include(self):
        """見出しの飾りを外してから条件を見る。配信（RSS）でも link_include で記事の場所を絞れる。分類は既定（科学）のまま。"""
        cfg = self.fix_words(json.loads(collect.CONFIG_PATH.read_text(encoding="utf-8")))
        cfg["sources"].append({"key": "lab", "name": "研究所", "kind": "研究機関", "url": "https://example.com/lab.xml", "default_category": "science",
                               "link_include": "/research/", "title_strip": r"^(?:[(\[][^)\]]{1,14}[)\]]\s*)+", "title_include": "^(?!.*(募集|開催))."})
        collect.CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
        rows = [("[機構](研究成果)新発売のイチゴの香りを解明", "research/1"), ("(研究成果)", "research/2"), ("[お知らせ]講演会を開催", "research/3"), ("学長のあいさつ", "news/4"), ("[開催報告]土の中の菌の新しい働きを発見", "research/5")]
        self.urls["https://example.com/lab.xml"] = ('<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>' + "".join(
            f"<item><title>{t}</title><link>https://example.com/{u}</link><pubDate>Fri, 04 Dec 2026 10:00:00 +0900</pubDate></item>" for t, u in rows)
            + "</channel></rss>").encode("utf-8")
        collect.run(self.args(), fetch=self.fetch, now=NOW)
        got = {t: x for t, x in self.load("science").items() if x["source"] == "研究所"}
        self.assertEqual(set(got), {"新発売のイチゴの香りを解明", "(研究成果)", "土の中の菌の新しい働きを発見"})  # 飾りの中の「開催」では落とさない
        self.assertEqual(got["新発売のイチゴの香りを解明"]["decided_by"], "rule")
        st = json.loads(collect.LATEST_PATH.read_text(encoding="utf-8"))["sources"]["lab"]
        self.assertEqual((st["fetched"], st["new"], st["skipped"]), (3, 3, 1))

    def test_date_with_era_in_parentheses(self):
        """「2026(R08). 12. 8　見出し」の形（水産研究・教育機構の一覧）。前の年の「12. 8」と取り違えない。"""
        page = "<ul><li><a href='/press/a.html'>2026(R08). 12. 4　温暖化しても豪雪は強まる</a></li><li><a href='/press/b.html'>2024(R06). 7. 8　大型クラゲの出現状況について</a></li><li><a href='/press/c.html'>2026(R08). 12. 2　2011年3月11日の津波の跡を解析</a></li></ul>"
        got = collect.parse_html_list(page, "https://example.com/", NOW)
        self.assertEqual([(x["title"], x["published"][:10]) for x in got], [("温暖化しても豪雪は強まる", "2026-12-04"), ("大型クラゲの出現状況について", "2024-07-08"), ("2011年3月11日の津波の跡を解析", "2026-12-02")])

    def test_isolated_category_does_not_mix(self):
        """科学の言葉でほかの情報源の記事を動かさず、科学の記事にほかの分類の⭐を付けない。注目キーワードは科学でも効く。"""
        cfg = json.loads(self.orig["CONFIG_PATH"].read_text(encoding="utf-8"))
        by = {s["key"]: s for s in cfg["sources"]}
        for key, title in (("maff", "「和食」に続き「伝統的酒造り」がユネスコ無形文化遺産に登録されました"), ("tdnet", "新種を発見した研究チームへの寄付のお知らせ")):
            self.assertNotEqual(collect.classify({"title": title, "summary": ""}, by[key], cfg)[0], "science", title)
        for key, title in (("nao", "銀河の合併が星の誕生を促すことを解明"), ("riken", "不正確さを許す量子計算の新手法")):
            self.assertEqual(collect.classify({"title": title, "summary": ""}, by[key], cfg)[::2], ("science", []), title)
        cfg["watch_keywords"] = ["銀河"]
        self.assertEqual(collect.classify({"title": "銀河の合併", "summary": ""}, by["nao"], cfg)[2], ["注目:銀河"])

    def test_feed_link_include_without_match_is_failure(self):
        """場所の名前が変わって1件も合わなくなったら、成功のふりをせず、失敗として残す。"""
        cfg = json.loads(collect.CONFIG_PATH.read_text(encoding="utf-8"))
        cfg["sources"].append({"key": "lab", "name": "研究所", "kind": "研究機関", "url": "https://example.com/lab.xml", "default_category": "science", "link_include": "/research/"})
        collect.CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
        self.urls["https://example.com/lab.xml"] = '<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><item><title>研究の成果</title><link>https://example.com/news/1</link></item></channel></rss>'.encode("utf-8")
        collect.run(self.args(), fetch=self.fetch, now=NOW)
        st = json.loads(collect.LATEST_PATH.read_text(encoding="utf-8"))["sources"]["lab"]
        self.assertFalse(st["ok"])

    def test_import_ignores_title_include(self):
        """ブラウザで補った記事は how を見て選んだものなので、見出しの条件に合わなくても取り込む。リンクの空白は開ける形に直す。"""
        self.add_trend_source([], title_include="^ファッション .*調査")
        path = self.tmp / "browser.json"
        path.write_text(json.dumps([{"source_key": "trendlab", "title": "古着についての調査", "link": "https://example.com/2026/1204 .html", "published": "2026-12-04"}], ensure_ascii=False), encoding="utf-8")
        self.assertEqual(collect.run(self.args(import_file=str(path)), fetch=self.fetch, now=NOW), 0)
        got = self.load("trend")["古着についての調査"]
        self.assertEqual((got["decided_by"], got["link"]), ("rule", "https://example.com/2026/1204%20.html"))

    def test_trend_words_do_not_pull_other_items(self):
        """流行の言葉に当たらない新商品・出店の見出しは、ほかの分類のまま。強い言葉がある見出しは流行へ入る。"""
        cfg = self.fix_words(json.loads(self.orig["CONFIG_PATH"].read_text(encoding="utf-8")))
        pr = {"key": "prtimes", "name": "PR TIMES", "default_category": "product"}
        for title, cat in (("トレンドのチェック柄マフラーを新発売", "product"), ("人気のファッションブランドが新店をオープン", "product"),
                           ("2026年「今年の一皿」を発表", "trend"), ("この冬のトレンドカラーは紫", "trend")):
            self.assertEqual(collect.classify({"title": title, "summary": ""}, pr, cfg)[0], cat, title)

    def test_broken_feed_sanitized_or_loose(self):
        bad = ('<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>'
               '<item><title>食品表示 Q&A を更新&nbsp;しました\x0b</title><link>https://www.caa.go.jp/a?x=1&y=2</link>'
               '<pubDate>Mon, 14 Dec 2026 10:00:00 +0900</pubDate></item></channel></rss>').encode("utf-8")
        items = collect.parse_feed(bad)  # 裸の & ・HTML 実体参照・制御文字を直して読む
        self.assertEqual(items[0]["title"], "食品表示 Q&A を更新 しました")
        self.assertEqual(items[0]["link"], "https://www.caa.go.jp/a?x=1&y=2")
        self.assertEqual(items[0]["published"], "2026-12-14T10:00:00+09:00")
        worse = ('<rss><channel><item><title><![CDATA[リコール情報 <b>回収</b>]]></title>'
                 '<link>https://www.caa.go.jp/b</link><description>a < b</description>'
                 '<pubDate>Mon, 14 Dec 2026 11:00:00 +0900</pubDate></item><item><title>x</item></channel>').encode("utf-8")
        loose = collect.parse_feed(worse)  # それでも読めなければ正規表現で拾う
        self.assertEqual([(x["title"], x["link"]) for x in loose], [("リコール情報 回収", "https://www.caa.go.jp/b")])
        with self.assertRaises(Exception):
            collect.parse_feed(b"<rss><channel><oops")

    def test_unreadable_feed_saved_for_debug(self):
        self.urls["https://example.invalid/x.xml"] = b"<rss><channel><oops"
        collect.run(self.args(), fetch=self.fetch, now=NOW)
        st = json.loads(collect.LATEST_PATH.read_text(encoding="utf-8"))["sources"]
        self.assertFalse(st["broken"]["ok"])
        self.assertIn("debug/broken.xml", st["broken"]["error"])
        self.assertEqual((self.tmp / "debug" / "broken.xml").read_bytes(), b"<rss><channel><oops")
        self.urls["https://example.invalid/x.xml"] = RSS2
        collect.run(self.args(), fetch=self.fetch, now=NOW)
        self.assertFalse((self.tmp / "debug" / "broken.xml").exists())  # 読めたら消す

    def test_html_titles_tidied_and_stored_fixed(self):
        page = ("<ul><li><span>2026年12月4日</span><a href='/houdou/pressrelease/2026/dec/261204_a.html'>"
                "<span></span>()株式会社テスト商事に対する勧告について</a></li>"
                "<li>2026年12月2日<a href='/houdou/teirei/2026/261202.html'>付け 事務総長定例会見記録</a></li></ul>")
        items = collect.parse_html_list(page, "https://www.jftc.go.jp/", NOW)
        self.assertEqual([x["title"] for x in items], ["株式会社テスト商事に対する勧告について", "事務総長定例会見記録"])
        cfg = json.loads(collect.CONFIG_PATH.read_text(encoding="utf-8"))
        cfg["sources"].append({"key": "jftc", "name": "公正取引委員会", "kind": "政府", "type": "html",
                               "url": "https://www.jftc.go.jp/x", "link_include": "jftc\\.go\\.jp/houdou/(pressrelease|teirei)/20\\d\\d/",
                               "default_category": "safety", "how": "報道発表"})
        collect.CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
        collect.DATA_DIR.mkdir(parents=True, exist_ok=True)
        day = NOW.isoformat(timespec="seconds")
        old = [{"id": "jftc-1", "title": "() 古い勧告について", "link": "https://www.jftc.go.jp/houdou/pressrelease/2026/dec/261201_b.html", "published": day, "category": "safety", "source": "公正取引委員会"},
               {"id": "jftc-2", "title": "()広報動画を公開しました", "link": "https://www.youtube.com/watch?v=x", "published": day, "category": "safety", "source": "公正取引委員会"},
               {"id": "jftc-3", "title": "過去の報道発表資料", "link": "https://www.jftc.go.jp/houdou/pressrelease/index.html", "published": day, "category": "safety", "source": "公正取引委員会"}]
        (collect.DATA_DIR / "safety.json").write_text(json.dumps({"items": old}, ensure_ascii=False), encoding="utf-8")
        self.urls["https://www.jftc.go.jp/x"] = b"<html><body><p>moved</p></body></html>"  # 新着が無い回でも保存済みを直す
        collect.run(self.args(), fetch=self.fetch, now=NOW)
        kept = {x["id"]: x["title"] for x in json.loads((collect.DATA_DIR / "safety.json").read_text(encoding="utf-8"))["items"] if x["id"].startswith("jftc-")}
        self.assertEqual(kept, {"jftc-1": "古い勧告について"})

    def test_extra_urls_merged_and_dated(self):
        now = datetime(2026, 12, 16, 1, 0, tzinfo=collect.JST)
        self.assertEqual(collect.fill_url("https://x/{prev_ymd}/{ymd}/{year}{mm}", now), "https://x/20261215/20261216/202612")
        day1 = (b'<rss><channel><item><title>A</title><link>https://t/a</link><pubDate>Wed, 16 Dec 2026 00:30:00 +0900</pubDate></item>'
                b'<item><title>B</title><link>https://t/b</link><pubDate>Tue, 15 Dec 2026 23:00:00 +0900</pubDate></item></channel></rss>')
        day0 = (b'<rss><channel><item><title>B</title><link>https://t/b</link><pubDate>Tue, 15 Dec 2026 23:00:00 +0900</pubDate></item>'
                b'<item><title>C</title><link>https://t/c</link><pubDate>Tue, 15 Dec 2026 09:00:00 +0900</pubDate></item></channel></rss>')
        pages = {"https://t/today": day1, "https://t/20261215": day0}
        src = {"key": "td", "name": "試験", "url": "https://t/today", "extra_urls": ["https://t/{prev_ymd}"]}
        got = collect.fetch_feed_source(src, lambda u: pages[u], now)
        self.assertEqual([e["title"] for e in got], ["A", "B", "C"])  # 重複を除いて新しい順
        del pages["https://t/20261215"]
        self.assertEqual(len(collect.fetch_feed_source(src, lambda u: pages[u], now)), 2)  # 一部が読めなくても続ける
        with self.assertRaises(ValueError):
            collect.fetch_feed_source(src, lambda u: (_ for _ in ()).throw(OSError("down")), now)

    def test_prune_drops_future_dates(self):
        cfg = json.loads(collect.CONFIG_PATH.read_text(encoding="utf-8"))
        items = [{"published": "2027-01-29T00:00:00+09:00"}, {"published": NOW.isoformat(timespec="seconds")}]
        self.assertEqual(collect.prune(items, cfg, "safety", NOW), [items[1]])  # 以前に拾った締切日の記事も消える

    def test_html_sources_fetched_and_failure_reported(self):
        cfg = json.loads(collect.CONFIG_PATH.read_text(encoding="utf-8"))
        cfg["sources"] += [
            {"key": "stat", "name": "総務省統計局", "kind": "政府", "type": "html", "url": "https://www.stat.go.jp/",
             "default_category": "stats", "how": "新着情報"},
            {"key": "jftc", "name": "公正取引委員会", "kind": "政府", "type": "html", "url": "https://www.jftc.go.jp/x",
             "default_category": "safety", "how": "報道発表"},
            {"key": "few", "name": "件数が少ない例", "kind": "政府", "type": "html", "url": "https://few.example.jp/",
             "default_category": "stats", "how": "新着", "min_items": 5}]
        collect.CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
        self.urls["https://www.stat.go.jp/"] = HTML_LI
        self.urls["https://www.jftc.go.jp/x"] = b"<html><body><p>moved</p></body></html>"
        self.urls["https://few.example.jp/"] = HTML_LI  # 3件しか取れない
        collect.run(self.args(), fetch=self.fetch, now=NOW)
        self.assertIn("消費者物価指数（全国）2026年10月分", self.load("stats"))
        st = json.loads(collect.LATEST_PATH.read_text(encoding="utf-8"))["sources"]
        self.assertTrue(st["stat"]["ok"])
        self.assertFalse(st["jftc"]["ok"])  # 拾えないときは失敗として残す（ブラウザ収集で補う合図）
        self.assertIn("日付付きのリンク", st["jftc"]["error"])
        self.assertFalse(st["few"]["ok"])  # min_items に届かなければ失敗扱い（見出し以外を1件だけ拾った場合など）
        self.assertIn("5件に届かない", st["few"]["error"])
        self.assertTrue((self.tmp / "debug" / "few.html").exists())  # 拾えなかったページの写しを残す（直す材料）
        self.assertFalse((self.tmp / "debug" / "stat.html").exists())

    def test_html_alt_urls_tried_in_order(self):
        src = {"key": "jftc", "name": "公正取引委員会", "type": "html", "url": "https://www.jftc.go.jp/a",
               "alt_urls": ["https://www.jftc.go.jp/{year}/index.html", "https://www.jftc.go.jp/c"], "min_items": 2}
        calls = []
        def fetch(url):
            calls.append(url)
            if url.endswith("/a"):
                raise OSError("HTTP Error 403: Forbidden")
            return HTML_TABLE
        entries = collect.fetch_html_source(src, fetch, NOW)
        self.assertEqual(len(entries), 2)
        self.assertEqual(calls, ["https://www.jftc.go.jp/a", f"https://www.jftc.go.jp/{NOW.year}/index.html"])  # 取れたら先は試さない
        with self.assertRaises(ValueError) as cm:
            collect.fetch_html_source(src, lambda u: (_ for _ in ()).throw(OSError("HTTP Error 403: Forbidden")), NOW)
        self.assertIn("403", str(cm.exception))
        self.assertFalse((self.tmp / "debug" / "jftc.html").exists())  # 1ページも読めなければ写しは無い

    def test_error_page_title_is_recorded(self):
        """サイトがエラーページに理由を書いていれば、番号と一緒に残す（インテージの年末年始の計画停止が、記録では「503」だけだった）。"""
        def reason(page, code=503, msg="Service Temporarily Unavailable"):
            err = urllib.error.HTTPError("https://example.jp/feed/", code, msg, {}, page)
            with mock.patch.object(collect.urllib.request, "urlopen", side_effect=err), self.assertRaises(ValueError) as cm:
                collect.fetch_feed_source({"key": "x", "name": "x", "url": "https://example.jp/feed/"}, collect.http_get, NOW)
            return str(cm.exception)
        page = '<html><head><meta charset="UTF-8"><title>\n メンテナンスのお知らせ｜株式会社インテージ</title></head><body>停止期間</body></html>'
        self.assertEqual(reason(io.BytesIO(page.encode("utf-8"))),
                         "https://example.jp/feed/ → HTTP Error 503: Service Temporarily Unavailable（メンテナンスのお知らせ｜株式会社インテージ）")
        plain = "https://example.jp/feed/ → HTTP Error 403: Forbidden"
        self.assertEqual(reason(io.BytesIO(b"<title>403 Forbidden</title>"), 403, "Forbidden"), plain)  # 番号だけの題は繰り返さない
        self.assertEqual(reason(io.BytesIO(b""), 403, "Forbidden"), plain)
        broken = mock.Mock(read=mock.Mock(side_effect=OSError("途中で切れた")))
        self.assertEqual(reason(broken, 403, "Forbidden"), plain)  # 理由が読めなくても、元のエラーは変えない

    def test_regulation_watch_marks_and_lists(self):
        """規制ウォッチ: 対象の官庁の記事で規制の語を含むものだけ⭐にし、一覧に出し、見直しで除外されない。"""
        cfg = json.loads(collect.CONFIG_PATH.read_text(encoding="utf-8"))
        cfg["regulation_watch"] = {"sources": ["caa"], "keywords": ["食品表示", "添加物", "機能性表示食品"], "exclude": ["届出情報の更新"]}
        caa = {"key": "caa", "name": "消費者庁", "kind": "政府", "default_category": "safety"}
        other = {"key": "fsa", "name": "金融庁", "kind": "政府", "default_category": "policy"}
        _, _, imp, _ = collect.classify({"title": "食品表示基準の一部改正について"}, caa, cfg)
        self.assertIn("規制:食品表示", imp)
        _, _, imp, _ = collect.classify({"title": "食品表示基準の一部改正について"}, other, cfg)
        self.assertFalse([r for r in imp if r.startswith("規制:")])  # 対象外の官庁は付けない
        _, _, imp, _ = collect.classify({"title": "消費者月間のお知らせ"}, caa, cfg)
        self.assertFalse([r for r in imp if r.startswith("規制:")])  # 語が無ければ付けない
        _, _, imp, _ = collect.classify({"title": "機能性表示食品制度届出データベース届出情報の更新 (12月18日)"}, caa, cfg)
        self.assertFalse([r for r in imp if r.startswith("規制:")])  # 除外の語があれば付けない
        self.assertEqual(collect.validate(cfg), [])
        cfg["regulation_watch"]["sources"] = ["nai"]
        self.assertTrue(any("regulation_watch" in e for e in collect.validate(cfg)))

        reg = {"id": "caa-1", "title": "添加物の使用基準の改正", "link": "https://www.caa.go.jp/a", "published": "2026-12-04",
               "source": "消費者庁", "category": "safety", "important": True, "important_reasons": ["規制:添加物"]}
        old = dict(reg, id="caa-0", link="https://www.caa.go.jp/z", published="2026-10-01")
        plain = dict(reg, id="caa-2", link="https://www.caa.go.jp/b", important=False, important_reasons=[])
        store = {"safety": [reg, old, plain]}
        rows = collect.write_regulation(store, cfg, NOW, 14)
        self.assertEqual([r["id"] for r in rows], ["caa-1"])  # 14日より古いもの・規制でないものは出さない
        self.assertEqual(rows[0]["keywords"], ["添加物"])
        self.assertTrue((self.tmp / "inbox" / "regulation.json").exists())
        self.assertIn("## 規制ウォッチ", collect.build_digest(store, cfg, NOW, {}))

        cfg["regulation_watch"]["sources"] = ["caa"]
        cfg["sources"] = [s for s in cfg["sources"] if s["key"] != "caa"] + [caa]
        untagged = dict(plain, title="食品表示基準の一部改正について")
        self.assertEqual(collect.retag_regulation({"safety": [untagged, dict(plain)]}, cfg), {"safety"})
        self.assertEqual(untagged["important_reasons"], ["規制:食品表示"])  # 保存済みの記事にも後から付く
        self.assertTrue(untagged["important"])
        self.assertEqual(collect.retag_regulation({"safety": [untagged]}, cfg), set())  # 2回目は変化なし

        decisions = self.tmp / "d.json"
        decisions.write_text(json.dumps([{"id": "caa-1", "category": "other"}]), encoding="utf-8")
        cfg2 = json.loads(collect.CONFIG_PATH.read_text(encoding="utf-8"))
        store2 = {k: [] for k in cfg2["categories"]}
        store2["safety"] = [dict(reg)]
        collect.apply_review(decisions, store2, cfg2, NOW, dry_run=True)
        self.assertEqual([(it["id"], it["decided_by"]) for it in store2["safety"]], [("caa-1", "agent")])  # 規制の記事は除外せず、見直し済みにする

    def test_regulation_survives_item_cap(self):
        """件数の上限で間引くとき、規制ウォッチの記事は消さない（論点を抜き出す前に消えるのを防ぐ）。保存期間は守る。"""
        cfg = json.loads(collect.CONFIG_PATH.read_text(encoding="utf-8"))
        cfg["max_items_per_category"] = 3
        cfg["categories"]["policy"].pop("max_items", None)

        def it(n, published, reg=False):
            return {"id": f"x-{n}", "published": published, "important_reasons": ["規制:添加物"] if reg else []}
        items = [it(n, f"2026-12-0{n}") for n in range(1, 6)] + [it(6, "2026-11-01", True), it(7, "2026-01-01", True)]
        kept = [i["id"] for i in collect.prune(items, cfg, "policy", NOW)]
        self.assertEqual(kept, ["x-5", "x-4", "x-6"])  # 上限3件のうち1件は古い規制の記事。保存期間（90日）を過ぎた x-7 は消す

    def test_regulation_list_is_pending_only_oldest_first(self):
        """抜き出し待ちの一覧: 抜き出し済みは出さない、古い順、手で足した記事も入る（収集した記事と二重にならない）。"""
        cfg = json.loads(collect.CONFIG_PATH.read_text(encoding="utf-8"))
        name = next(s["name"] for s in cfg["sources"] if s["key"] == "caa")

        def it(link, published):
            return {"id": collect.item_id("caa", link), "title": "添加物の使用基準の改正", "link": link, "published": published,
                    "source": name, "summary": "", "important_reasons": ["規制:添加物"]}
        new, mid, done = it("https://www.caa.go.jp/n", "2026-12-04"), it("https://www.caa.go.jp/m", "2026-11-01"), it("https://www.caa.go.jp/d", "2026-12-01")
        collect.REGULATION_DIR.mkdir()
        (collect.REGULATION_DIR / f"{done['id']}.json").write_text("{}", encoding="utf-8")
        collect.REGULATION_EXTRA.write_text(json.dumps({"items": [
            {"source_key": "caa", "title": "手で足した記事", "link": "https://www.caa.go.jp/x", "published": "2026-10-01"},
            {"source_key": "caa", "title": "二重", "link": "https://www.caa.go.jp/n", "published": "2026-12-04"},
            {"source_key": "nai", "title": "知らない情報源", "link": "https://example.com/", "published": "2026-12-04"},
        ]}, ensure_ascii=False), encoding="utf-8")
        rows = collect.write_regulation({"safety": [new, done, mid]}, cfg, NOW)
        self.assertEqual([r["link"][-1] for r in rows], ["x", "m", "n"])
        self.assertEqual(rows[2]["title"], "添加物の使用基準の改正")  # 収集した記事のほうを使う

    def test_shipped_watch_covers_consumption_tax(self):
        """出荷時の設定で、消費税率の変更が規制ウォッチに入ること（見出しは2026-12の実物）。税の話でも税率に触れないものは入れない。"""
        cfg = json.loads(self.orig["CONFIG_PATH"].read_text(encoding="utf-8"))
        src = {s["key"]: s for s in cfg["sources"]}
        for key, title, want in (
                ("mof", "令和９年度及び令和10年度の飲食料品に係る消費税率の臨時的な引下げに関する政省令", True),
                ("jftc", "飲食料品の消費税率引下げに伴う特設ページの開設について", True),
                ("maff", "飲食料品消費税率の臨時的な引下げに伴う食品事業者及び外食事業者への支援策に関する地方説明会の開催について", True),
                ("mof", "令和８年度 10月末租税及び印紙収入、収入額調", False)):
            _, _, imp, _ = collect.classify({"title": title}, src[key], cfg)
            self.assertEqual("規制:消費税率" in imp, want, title)

    def test_shipped_config_catches_rice_rule(self):
        """出荷時の設定で、米穀の省令改正案（2026-12-23の実物）が規制ウォッチに入り、米の流通統計は入らないこと。"""
        cfg = json.loads((Path(collect.__file__).parent / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(collect.validate(cfg), [])
        by_key = {s["key"]: s for s in cfg["sources"]}
        for key, title, want in [
            ("egov_pcm", "米穀の出荷販売事業者が遵守すべき事項を定める省令及び米穀等の取引等に係る情報の記録に関する省令の一部を改正する省令案についての意見・情報の募集について", True),
            ("maff", "令和8年11月の米穀流通の動向（集荷、販売、民間在庫）", False),
        ]:
            _, _, imp, _ = collect.classify({"title": title, "summary": ""}, by_key[key], cfg)
            self.assertEqual("規制:米穀" in imp, want, title)

    def test_second_look_lists_unmarked_food_items(self):
        """念のため確認: 規制の印が無い食品系の意見募集だけを件名で出し、印は付けず、論点の抜き出しにも回さない。"""
        cfg = json.loads((Path(collect.__file__).parent / "config.json").read_text(encoding="utf-8"))
        name = next(s["name"] for s in cfg["sources"] if s["key"] == "egov_pcm")

        def item(n, summary, days=1, source=name, reasons=()):
            return {"id": f"e-{n}", "title": f"規則の改正案{n}", "link": f"https://example.go.jp/{n}", "source": source, "category": "policy",
                    "published": (NOW - collect.timedelta(days=days)).isoformat(), "summary": summary, "important_reasons": list(reasons)}
        store = {"policy": [item(1, "農林水産省農産局"), item(2, "国土交通省航空局"), item(3, "農林水産省", days=20),
                            item(4, "農林水産省", source="別の発表元"), item(5, "農林水産省", reasons=["規制:添加物"])]}
        self.assertEqual([it["id"] for it in collect.second_look_items(store, cfg, NOW)], ["e-1"])
        self.assertIn("## 念のため確認（規制の語に当たらなかった食品系の意見募集 1 件", collect.build_digest(store, cfg, NOW, {}))
        self.assertEqual(store["policy"][0]["important_reasons"], [])
        self.assertEqual([r["id"] for r in collect.write_regulation(store, cfg, NOW, 14)], ["e-5"])
        del cfg["regulation_watch"]["second_look"]
        self.assertEqual(collect.second_look_items(store, cfg, NOW), [])  # 設定が無ければ出さない
        cfg["regulation_watch"]["second_look"] = {"sources": ["nai"], "words": []}
        self.assertEqual(len([e for e in collect.validate(cfg) if "second_look" in e]), 2)

    def test_shipped_regulation_extra_is_valid(self):
        """リポジトリに入れてある「手で足す記事」が全件使えること（書き間違いがあると黙って対象から外れるため）。"""
        collect.REGULATION_EXTRA = self.orig["REGULATION_EXTRA"]
        cfg = json.loads(self.orig["CONFIG_PATH"].read_text(encoding="utf-8"))
        raw = json.loads(collect.REGULATION_EXTRA.read_text(encoding="utf-8"))["items"]
        self.assertEqual(len(collect.regulation_extra(cfg)), len(raw))

    def test_export_writes_drive_layout(self):
        collect.run(self.args(), fetch=self.fetch, now=NOW)
        out = self.tmp / "export"
        self.assertEqual(collect.main(["--export", str(out)]), 0)
        self.assertTrue((out / "ダイジェスト" / "一次情報ダイジェスト.md").exists())
        self.assertEqual(sorted(p.name for p in (out / "データベース").iterdir()),
                         sorted(f"一次情報DB-{k}.txt" for k in collect.CATEGORIES))


    def test_export_fails_when_drive_is_not_writable(self):
        """書き出し先に書けないときは 1 を返す（無人実行で失敗を見逃さないため）。"""
        blocker = self.tmp / "file"
        blocker.write_text("x", encoding="utf-8")
        self.assertEqual(collect.main(["--export", str(blocker / "sub")]), 1)
    def test_agent_review_roundtrip(self):
        import io
        from contextlib import redirect_stdout
        collect.run(self.args(), fetch=self.fetch, now=NOW)
        buf = io.StringIO()
        with redirect_stdout(buf):
            collect.run(self.args(review=True), now=NOW)
        rows = json.loads(buf.getvalue())
        titles = {r["title"]: r["id"] for r in rows}
        self.assertIn("令和8年度物流パートナーシップ優良事業者を募集します", titles)
        self.assertNotIn("食品表示法の一部を改正する法律案を閣議決定", titles)  # 規則で決まったものは出ない
        decisions = self.tmp / "review.json"
        decisions.write_text(json.dumps([
            {"id": titles["令和8年度物流パートナーシップ優良事業者を募集します"], "category": "other", "important": False},
            {"id": "unknown", "category": "policy", "important": False},
        ]), encoding="utf-8")
        self.assertEqual(collect.run(self.args(apply_review=str(decisions)), now=NOW), 0)
        self.assertNotIn("令和8年度物流パートナーシップ優良事業者を募集します", self.load("policy"))

    def test_reused_link_brings_in_the_next_release(self):
        # 統計は毎回同じリンクで公表される。公表日が新しければ次の回とみなして入れ替える（労働力調査の 2026年11月分を拾えなかった）
        url, http = "https://www.e-stat.go.jp/whats-new", "http://www.e-stat.go.jp"
        names = {"kakei": "家計調査", "byoin": "病院報告", "annai": "利用案内"}

        def stored():
            return json.loads((self.tmp / "data" / "stats.json").read_text(encoding="utf-8"))["items"]

        def run(days, date, reused=True, base="", watch=()):
            cfg = self.fix_words(json.loads(collect.CONFIG_PATH.read_text(encoding="utf-8")))
            cfg["categories"]["stats"]["keywords"], cfg["watch_keywords"] = ["家計"], list(watch)
            cfg["sources"] = [{"key": "estat", "name": "e-Stat 新着統計", "kind": "政府", "type": "html", "url": url,
                               "default_category": "stats", "how": "新着", "title_min": 3, "link_reused": reused}]
            collect.CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
            self.urls[url] = "<ul>" + "".join(f"<li>{date} <a href='{base}/stat-search/files?toukei={k}'>{t}</a></li>" for k, t in names.items()) + "</ul>"
            collect.run(self.args(), fetch=self.fetch, now=NOW + timedelta(days=days))
            return sorted((i["title"], i["published"][:10], i["decided_by"]) for i in stored())

        def review(days):  # 病院報告は⭐にして残し、利用案内は外す
            decisions = self.tmp / "review.json"
            decisions.write_text(json.dumps([{"id": i["id"], "category": "stats" if i["title"] == "病院報告" else "other", "important": True}
                                             for i in stored() if i["decided_by"] == "fallback"]), encoding="utf-8")
            collect.run(self.args(apply_review=str(decisions)), now=NOW + timedelta(days=days))

        run(0, "2026.12.4", reused=False)
        run(1, "2026.12.4")
        self.assertEqual(json.loads(collect.LATEST_PATH.read_text(encoding="utf-8"))["new_items"], [])  # 設定を足す前に集めた回は、新着にしない
        review(1)
        first = [("家計調査", "2026-12-04", "rule"), ("病院報告", "2026-12-04", "agent")]
        self.assertEqual(run(2, "2026.12.4"), first)  # 同じ回は足さない。見直しで外した記事も戻らない
        self.assertEqual(run(34, "2027.1.8", reused=False), first)  # 設定の無い情報源は、日付だけが動いても足さない
        second = [("利用案内", "2027-01-08", "fallback"), ("家計調査", "2027-01-08", "rule"), ("病院報告", "2027-01-08", "agent")]
        self.assertEqual(run(35, "2027.1.8", watch=["病院"]), second)  # 前の回と入れ替わる。名前が同じなら、見直した判定を引き継ぐ
        self.assertEqual([i["important_reasons"] for i in stored() if i["title"] == "病院報告"], [["注目:病院", "エージェント判定"]])
        review(35)
        self.assertEqual(run(36, "2027.1.8", base=http), second[1:])  # http と https だけの違いは、同じ回
        del names["annai"]
        self.assertEqual(run(37, "2026.12.4"), second[1:])  # 前の回には戻らない
        names["byoin"] = "病院報告（確報）"
        self.assertEqual(run(42, "2027.1.15", base=http),
                         [("家計調査", "2027-01-15", "rule"), ("病院報告（確報）", "2027-01-15", "fallback")])  # 名前が違えば、見直しに回す

    def test_two_releases_of_one_link_keep_the_newer(self):
        # 配信や取り込みに前の回と今の回が一緒に載っていても、残すのは新しいほうだけ
        url, link = "https://www.stat.go.jp/whatsnew/news.rdf", "https://www.stat.go.jp/data/{}/index.html"
        cfg = self.fix_words(json.loads(collect.CONFIG_PATH.read_text(encoding="utf-8")))
        cfg["sources"] = [{"key": "stat", "name": "総務省統計局", "kind": "政府", "url": url, "default_category": "stats", "link_reused": True}]
        collect.CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
        self.urls[url] = ('<rss version="2.0"><channel>' + "".join(
            f"<item><title>労働力調査 2026年{m}月分</title><link>{link.format('roudou')}</link><pubDate>{d} Dec 2026 08:30:00 +0900</pubDate></item>"
            for m, d in ((10, "01"), (11, "04"))) + "</channel></rss>").encode()
        collect.run(self.args(), fetch=self.fetch, now=NOW)
        inbox = self.tmp / "in.json"
        inbox.write_text(json.dumps([{"source_key": "stat", "title": f"家計調査 2026年{m}月分", "link": link.format("kakei"), "published": d}
                                     for m, d in ((9, "2026-11-06"), (10, "2026-12-04"))], ensure_ascii=False), encoding="utf-8")
        collect.run(self.args(import_file=str(inbox)), now=NOW)
        self.assertEqual(set(self.load("stats")), {"労働力調査 2026年11月分", "家計調査 2026年10月分"})

    def test_http_and_https_links_are_the_same_article(self):
        """リンクの http と https だけが違う記事は、新しく足さない。前に両方保存した分は1件にまとめる（⭐は残す）。"""
        url = next(u for u, body in self.urls.items() if body is CAA)
        collect.run(self.args(), fetch=self.fetch, now=NOW)
        before = {k: list(self.load(k)) for k in collect.CATEGORIES}
        self.urls[url] = CAA.replace(b"https://www.caa.go.jp", b"http://www.caa.go.jp")
        collect.run(self.args(), fetch=self.fetch, now=NOW)
        self.assertEqual(json.loads(collect.LATEST_PATH.read_text(encoding="utf-8"))["new_items"], [])
        self.assertEqual({k: list(self.load(k)) for k in collect.CATEGORIES}, before)

        first = next(it for it in self.load("safety").values() if it["link"].endswith("/notice/1"))
        self.assertNotIn("エージェント判定", first["important_reasons"])
        twin = dict(first, id=collect.item_id("caa", "http://www.caa.go.jp/notice/1"), link="http://www.caa.go.jp/notice/1",
                    collected_at="2026-12-06T00:00:00+09:00", important=True, important_reasons=["エージェント判定"])
        path = collect.DATA_DIR / "safety.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["items"].insert(0, twin)
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        collect.run(self.args(), fetch=self.fetch, now=NOW)
        kept = [it for it in json.loads(path.read_text(encoding="utf-8"))["items"] if it["link"].endswith("/notice/1")]
        self.assertEqual([it["id"] for it in kept], [first["id"]])  # 先に集めたほうが残る
        self.assertTrue(kept[0]["important"])
        self.assertIn("エージェント判定", kept[0]["important_reasons"])  # ⭐の理由は、消したほうの分も残す

    def test_trivia_list(self):
        """豆知識の題材: 決めた情報源の、題材の語がある直近の記事を、題材の順にまとめて1つの一覧にする。"""
        cfg = json.loads(self.orig["CONFIG_PATH"].read_text(encoding="utf-8"))
        cfg["trivia"] = {"days": 60, "max_per_topic": 2, "sources": ["kyoto_u", "u_tokyo"], "always": {"intage": "暮らし"},
                         "topics": {"食べ物": ["うどん"], "暮らし": ["初詣"], "生き物": ["魚", "カニ"]}, "exclude": ["治療"]}

        def it(n, key, title, published="2026-12-01"):
            return {"id": f"{key}-{n}", "title": title, "link": f"https://example.jp/{n}", "published": published, "source": key,
                    "summary": "", "category": "science", "important": False}
        store = {"science": [
            it(1, "kyoto_u", "魚も「立体視」で距離を測っていた―実験で解明", "2026-12-04"),
            it(2, "u_tokyo", "魚も立体視で距離を測っていた――京都大学と共同", "2026-12-03"),  # 同じ成果の別の発表
            it(3, "kyoto_u", "老化のメカニズムを解明", "2026-12-02"),                         # 「カニ」は別の語の一部
            it(4, "kyoto_u", "カニの殻の新しい使い道"),
            it(5, "kyoto_u", "魚の油を使う治療の研究"),                                       # 外す語
            it(6, "riken", "魚の群れの動き"),                                                 # 決めた情報源ではない
            it(7, "kyoto_u", "うどんが伸びるしくみ", "2026-10-01"),                           # 60日より前
            it(8, "u_tokyo", "うどんのコシの正体"),
            it(9, "kyoto_u", "川の魚が海へ下る理由", "2026-11-01"),                           # 1つの題材は2件まで
        ], "trend": [it(10, "intage", "推し活にかけるお金", "2026-11-20")]}
        items = collect.trivia_items(store, cfg, NOW)
        self.assertEqual([(i["topic"], i["id"].rsplit("-", 1)[1]) for i in items], [("食べ物", "8"), ("暮らし", "10"), ("生き物", "1"), ("生き物", "4")])
        self.assertEqual(set(items[0]), {"topic", *collect.TRIVIA_FIELDS})
        self.assertEqual(collect.validate(cfg), [])
        cfg["trivia"]["sources"] = ["nai"]
        self.assertTrue(any("trivia" in e for e in collect.validate(cfg)))

    def test_trivia_file_is_rewritten_only_when_it_changes(self):
        """一覧は data/trivia.json に保存し、中身が同じ回は書き直さない（毎時のコミットを増やさない）。"""
        cfg = json.loads(collect.CONFIG_PATH.read_text(encoding="utf-8"))
        cfg["trivia"].update(topics={"調査": ["農業構造"]}, exclude=[])
        collect.CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
        path = collect.DATA_DIR / "trivia.json"
        collect.run(self.args(), fetch=self.fetch, now=NOW)
        first = path.read_text(encoding="utf-8")
        self.assertEqual([i["title"] for i in json.loads(first)["items"]], ["令和8年 農業構造動態調査結果"])
        collect.run(self.args(), fetch=self.fetch, now=NOW.replace(hour=18))
        self.assertEqual(path.read_text(encoding="utf-8"), first)
        decisions = self.tmp / "review.json"
        decisions.write_text(json.dumps([{"id": json.loads(first)["items"][0]["id"], "category": "other"}]), encoding="utf-8")
        collect.run(self.args(apply_review=str(decisions)), now=NOW)
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["items"], [])  # 見直しで外した記事は、題材からも消える

    def test_shipped_trivia_picks(self):
        """出荷時の設定で、題材に向く見出しを選び、向かない見出しを選ばないこと（見出しは2026-12の実物）。"""
        cfg = json.loads(self.orig["CONFIG_PATH"].read_text(encoding="utf-8"))
        rows = [
            ("maff", "「稲庭うどん」をはじめとする4産品を、地理的表示（GI）として登録", "食べ物"),
            ("intage", "初詣の「狙い目時間」、10年でどう変わった？位置情報ビッグデータで見る全国の初詣", "暮らしと季節"),
            ("bunka", "「書道」のユネスコ無形文化遺産代表一覧表登録", "ことばと歴史"),
            ("kyoto_u", "船舶音と共存するスナメリ―10年にわたる音響観測から見えてきたこと―", "生き物"),
            ("riken", "エタノール処理で植物が塩害に強くなる仕組みを解明", "植物と森"),
            ("jamstec", "太平洋プレートの下に15億年以上前の地球の記録を発見", "宇宙と地球"),
            ("maff", "宮崎県で確認された高病原性鳥インフルエンザ（国内7例目）の遺伝子解析結果並びに患畜及びNA亜型の確定について", None),
            ("maff", "令和8年11月の米穀流通の動向（集荷、販売、民間在庫）", None),
            ("mof", "日米財務大臣会談（令和8年12月3日（木））", None),
            ("kyoto_u", "マウスの体内で多能性幹細胞から機能的な心臓を丸ごと作製することに成功", None),
            ("jaxa", "H3ロケット12号機によるSDA衛星の打上げ", None),
            ("prtimes", "九州の甘口か、関東の生姜醤油か。大分の郷土料理「りゅうきゅう」に食べ比べ商品が12月から新登場！", None),
        ]
        store = {"science": [{"id": f"{k}-{n}", "title": t, "link": "", "published": "2026-12-04"} for n, (k, t, _) in enumerate(rows)]}
        got = {i["title"]: i["topic"] for i in collect.trivia_items(store, cfg, NOW)}
        self.assertEqual(got, {t: topic for _, t, topic in rows if topic})

    def test_review_move_updates_category(self):
        import io
        from contextlib import redirect_stdout
        collect.run(self.args(), fetch=self.fetch, now=NOW)
        buf = io.StringIO()
        with redirect_stdout(buf):
            collect.run(self.args(review=True), now=NOW)
        row = json.loads(buf.getvalue())[0]
        target = "stats" if row["category"] != "stats" else "policy"
        decisions = self.tmp / "review.json"
        decisions.write_text(json.dumps([{"id": row["id"], "category": target, "important": False}]), encoding="utf-8")
        self.assertEqual(collect.run(self.args(apply_review=str(decisions)), now=NOW), 0)
        path = collect.DATA_DIR / f"{target}.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        moved = [it for it in data["items"] if it["id"] == row["id"]]
        self.assertEqual(len(moved), 1)
        self.assertEqual(moved[0]["category"], target)
        # 以前の版で食い違ったまま保存された記事も、読み込み時にファイルの分類へ直る
        moved[0]["category"] = row["category"]
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        cfg = json.loads(collect.CONFIG_PATH.read_text(encoding="utf-8"))
        fixed = set()
        store = collect.load_store(cfg, fixed)
        self.assertTrue(all(it["category"] == target for it in store[target]))
        self.assertEqual(fixed, {target})
        # 新着が無い回でも、直した分類はファイルに保存し直される
        collect.run(self.args(), fetch=self.fetch, now=NOW)
        saved = json.loads(path.read_text(encoding="utf-8"))["items"]
        self.assertTrue(all(it["category"] == target for it in saved))


if __name__ == "__main__":
    unittest.main()
