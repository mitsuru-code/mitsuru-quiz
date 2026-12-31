"""
一次情報コレクター。政府機関・企業発表・適時開示のRSSを定期的に集め、7つの分類に振り分けて保存する。

  分類: policy(政策・法令) / product(新商品・サービス) / corporate(企業情報・決算IR)
        / stats(統計・経済指標) / safety(安全・リスク・行政処分) / trend(ファッション・流行)
        / science(科学・自然・文化)

GitHub Actions から毎時実行される（.github/workflows/ichiji-collect.yml）。
分類ごとに更新間隔（config.json の every_hours）を持ち、期限が来た情報源だけ取りに行く。

出力（変更があればワークフローがコミットする）:
  ichiji/data/<分類>.json  分類ごとの蓄積（新しい順。retention_days / max_items_per_category で間引く）
  ichiji/data/trivia.json  豆知識の題材になりそうな記事の一覧（config.json の trivia で選ぶ）
  ichiji/latest.json       直近の実行結果（情報源ごとの成否・今回の新着）
  ichiji/digest.md         スマホで読む用の要約（分類ごとの重要・新着）
  ichiji/state.json        情報源ごとの最終取得時刻

分類はキーワード規則で行う。規則で決まらなかったものは次のどちらかで判定する（どちらも任意）:
  - Antigravity のエージェントが --review で一覧を見て判定し、--apply-review で反映（API代なし）
  - --llm 指定時に API で判定（GEMINI_API_KEY があれば Gemini Flash、無ければ Claude Haiku。見出しのみ送信）
RSSの無いサイト（統計局など）は type "html" として一覧ページのHTMLから「日付の付いたリンク」を拾う（PC不要）。
拾えなかったときは Antigravity の /browser で集め、--import で同じ規則に通して取り込む（予備）。

使い方:
  python ichiji/collect.py                 # 期限が来た情報源だけ取得
  python ichiji/collect.py --force         # 全情報源を取得
  python ichiji/collect.py --category safety --force   # 1分類の情報源だけ取得
  python ichiji/collect.py --dry-run       # 取得・分類するが書き込まない
  python ichiji/collect.py --llm           # 規則で決まらない見出しをAPIで分類
  python ichiji/collect.py --import ichiji/inbox/browser.json   # ブラウザで集めた記事を取り込む
  python ichiji/collect.py --review        # 規則で決まらなかった記事の一覧（JSON）
  python ichiji/collect.py --apply-review ichiji/inbox/review.json   # 見直し結果を反映
  python ichiji/collect.py --regulation [DAYS]   # 規制ウォッチの直近の記事を ichiji/inbox/regulation.json に書き出す
  python ichiji/collect.py --validate      # config.json（集めたい情報の設定）の書き間違いを調べる
  python ichiji/collect.py --export DIR    # ダイジェストと検索用データベースを DIR に書き出す（クラウドからドライブへ送る用）
"""
import argparse
import hashlib
import html
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path

BASE = Path(__file__).resolve().parent
CONFIG_PATH = BASE / "config.json"
DATA_DIR = BASE / "data"
DEBUG_DIR = BASE / "debug"          # HTML 型で拾えなかったページの写し（抽出の直し方を考える材料）
STATE_PATH = BASE / "state.json"
LATEST_PATH = BASE / "latest.json"
DIGEST_PATH = BASE / "digest.md"
INBOX_DIR = BASE / "inbox"           # git の対象外。エージェントとの受け渡し用
REGULATION_DIR = BASE / "regulation"  # 抜き出した規制の論点（<記事のid>.json。スキル ichiji-regulation が書く）
REGULATION_EXTRA = BASE / "regulation_extra.json"  # 規制ウォッチに手で足す記事（自動で拾えなかったもの）

CATEGORIES = ("policy", "product", "corporate", "stats", "safety", "trend", "science")
JST = timezone(timedelta(hours=9))
UA = "Mozilla/5.0 (primary-source collector; RSS reader)"
DROP_PARAMS = {"utm_source", "utm_medium", "utm_campaign", "utm_content", "utm_term", "source"}
# 定期処理なのでモデルIDは固定。変更時は test_collect.py の試験セットで比較してから
CLAUDE_MODEL = "claude-haiku-5-5"
GEMINI_MODEL = "gemini-3.8-flash"
SEEN_LIMIT = 8000                # 既読IDの保持件数（TDnetは1日数百件出るため数日分）
LLM_MAX_ITEMS = 60               # 1回の実行でHaikuに送る見出しの上限（費用の上限）


# ---------------------------------------------------------------- 取得・解析

def http_get(url, timeout=25):
    # 名乗りの UA は変えずに、ブラウザと同じ Accept 系の見出しを付ける（見出しの無い要求を拒むサイト向け）
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "ja,en;q=0.5"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except urllib.error.HTTPError as e:  # 「503」だけでは故障か計画停止か分からないので、エラーページの題も記録に残す
        title = error_page_title(e)
        if title:
            e.msg = f"{e.msg}（{title}）"
        raise


def error_page_title(resp):
    """サイトが返したエラーページの題（「メンテナンスのお知らせ」など）。読めないときや、「403 Forbidden」のように番号だけの題は空"""
    try:
        m = re.search(r"<title[^>]*>(.*?)</title>", decode_html(resp.read(20_000)), re.I | re.S)
    except Exception:  # 理由が読めなくても、元のエラーはそのまま伝える
        return ""
    title = clean_text(m.group(1), 30) if m else ""
    return "" if re.search(r"\b[45]\d\d\b", title) else title


def decode_xml(raw):
    """XML宣言の encoding で文字列化する。expat は Shift_JIS 等のマルチバイトを直接読めないため。"""
    head = raw[:200].decode("ascii", errors="ignore")
    m = re.search(r'encoding=["\']([A-Za-z0-9_\-]+)["\']', head)
    enc = (m.group(1) if m else "utf-8").lower()
    if enc in ("shift_jis", "shift-jis", "sjis", "x-sjis"):
        enc = "cp932"  # 官公庁サイトの Shift_JIS は機種依存文字を含むことがある
    try:
        text = raw.decode(enc)
    except (LookupError, UnicodeDecodeError):
        text = raw.decode("utf-8", errors="replace")
    text = text.lstrip("﻿")
    return re.sub(r"^\s*<\?xml[^>]*\?>", "", text, count=1)


def local(tag):
    return tag.split("}")[-1]


def clean_text(s, limit=None):
    if not s:
        return ""
    s = html.unescape(re.sub(r"<[^>]+>", " ", s))
    s = re.sub(r"\s+", " ", s).strip()
    if limit and len(s) > limit:
        s = s[:limit].rstrip() + "…"
    return s


def clean_link(link):
    p = urllib.parse.urlsplit(link.strip())
    q = [(k, v) for k, v in urllib.parse.parse_qsl(p.query, keep_blank_values=True) if k not in DROP_PARAMS]
    return urllib.parse.urlunsplit((p.scheme, p.netloc, p.path.replace(" ", "%20"), urllib.parse.urlencode(q), ""))


def parse_date(s):
    if not s:
        return None
    s = s.strip()
    try:
        dt = parsedate_to_datetime(s)  # RSS 2.0 の pubDate（RFC 822）
    except (TypeError, ValueError):
        dt = None
    if dt is None:
        iso = s.replace("Z", "+00:00")
        iso = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", iso)  # +0900 → +09:00
        try:
            dt = datetime.fromisoformat(iso)
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=JST)
    return dt.astimezone(JST).isoformat(timespec="seconds")


XML_ENTITIES = {"amp", "lt", "gt", "quot", "apos"}


def sanitize_xml(text):
    """官公庁のフィードに混じる XML として不正な文字を直す（制御文字・裸の & ・HTML 名前付き実体参照）。"""
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)

    def ent(m):
        name = m.group(1)
        if name in XML_ENTITIES:
            return m.group(0)
        ch = html.unescape(m.group(0))
        return html.escape(ch, quote=False) if ch != m.group(0) else "&amp;" + m.group(0)[1:]
    text = re.sub(r"&([A-Za-z][A-Za-z0-9]*);", ent, text)
    return re.sub(r"&(?!(?:[A-Za-z][A-Za-z0-9]*|#\d+|#[xX][0-9A-Fa-f]+);)", "&amp;", text)


def _rx_text(s):
    s = re.sub(r"<!\[CDATA\[(.*?)\]\]>", r"\1", s or "", flags=re.S)
    return clean_text(s)


def parse_feed_loose(text):
    """XML として読めないフィードから、item / entry ごとに見出し・リンク・日付を正規表現で拾う（最後の手段）。"""
    out = []
    for m in re.finditer(r"<(item|entry)\b([^>]*)>(.*?)</\1\s*>", text, re.S | re.I):
        attrs, body = m.group(2), m.group(3)
        t = re.search(r"<title\b[^>]*>(.*?)</title\s*>", body, re.S | re.I)
        title = _rx_text(t.group(1)) if t else ""
        link = None
        for lm in re.finditer(r"<link\b([^>]*?)/?>(?:(.*?)</link\s*>)?", body, re.S | re.I):
            href = re.search(r'href=["\']([^"\']+)', lm.group(1))
            rel = re.search(r'rel=["\']([^"\']+)', lm.group(1))
            if href and (not rel or rel.group(1) == "alternate"):
                link = html.unescape(href.group(1))
                break
            if lm.group(2) and lm.group(2).strip() and not link:
                link = html.unescape(_rx_text(lm.group(2)))
        if not link:
            about = re.search(r'rdf:about=["\']([^"\']+)', attrs)
            link = html.unescape(about.group(1)) if about else None
        d = re.search(r"<(?:pubDate|dc:date|published|updated|issued)\b[^>]*>(.*?)</", body, re.S | re.I)
        s = re.search(r"<(?:description|summary|content)\b[^>]*>(.*?)</(?:description|summary|content)\s*>", body, re.S | re.I)
        if title and link:
            out.append({"title": title, "link": clean_link(link), "published": parse_date(_rx_text(d.group(1))) if d else None,
                        "summary": clean_text(html.unescape(_rx_text(s.group(1))), 200) if s else ""})
    return out


def parse_feed(raw):
    """RSS 1.0 / RSS 2.0 / Atom を共通形式 [{title, link, published, summary}] にする。
    XML として壊れていれば、不正な文字を直して読み直し、それでもだめなら正規表現で拾う。"""
    text = decode_xml(raw)
    try:
        root = ET.fromstring(text)
    except ET.ParseError as first:
        try:
            root = ET.fromstring(sanitize_xml(text))
        except ET.ParseError:
            out = parse_feed_loose(text)
            if not out:
                raise first
            return out
    out = []
    for node in root.iter():
        if local(node.tag) not in ("item", "entry"):
            continue
        title = link = summary = date = None
        for child in node:
            tag = local(child.tag)
            text = child.text or ""
            if tag == "title":
                title = clean_text(text)
            elif tag == "link":
                href = child.get("href")
                rel = child.get("rel", "alternate")
                if href and rel == "alternate":
                    link = href
                elif text.strip() and not link:
                    link = text.strip()
            elif tag in ("description", "summary", "content", "encoded") and not summary:
                summary = clean_text(text, 200)
            elif tag in ("pubDate", "date", "published", "updated", "issued") and not date:
                date = parse_date(text)
        if not link:
            about = node.get("{http://www.w3.org/1999/02/22-rdf-syntax-ns#}about")
            link = about
        if title and link:
            out.append({"title": title, "link": clean_link(link), "published": date, "summary": summary or ""})
    return out


# ---- RSSの無いサイト（type: "html"）: 一覧ページから「日付の付いたリンク」を拾う

ERA = {"令和": 2018, "平成": 1988}
DATE_RES = [
    (re.compile(r"(20\d{2})\s*[(（][RＲ]\d{1,2}[)）]\s*[.．]\s*(\d{1,2})\s*[.．]\s*(\d{1,2})"), "ymd"),  # 2026(R08). 12. 8（水産研究・教育機構。見出しの中の別の日付より先に見る）
    (re.compile(r"(令和|平成)\s*(\d{1,2}|元)\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日"), "era"),
    (re.compile(r"(20\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日"), "ymd"),
    (re.compile(r"(20\d{2})[./\-](\d{1,2})[./\-](\d{1,2})"), "ymd"),
    (re.compile(r"\b[RＲ](\d{1,2})[.．](\d{1,2})[.．](\d{1,2})\b"), "r"),
    (re.compile(r"(?<![\d年])(\d{1,2})\s*月\s*(\d{1,2})\s*日"), "md"),
]
BLOCK_TAGS = {"li", "tr", "td", "dt", "dd", "p", "div", "section", "article", "h2", "h3", "h4", "h5", "table", "ul", "ol", "dl"}
SKIP_TAGS = {"script", "style", "noscript", "head", "nav", "header", "footer"}


def find_jdate(text, now):
    """日本語の日付表記（令和8年12月5日・2026年12月5日・2026.12.05・R8.12.5・12月5日）を探して ISO 形式で返す。"""
    for rx, kind in DATE_RES:
        m = rx.search(text or "")
        if not m:
            continue
        try:
            if kind == "era":
                y = ERA[m.group(1)] + (1 if m.group(2) == "元" else int(m.group(2)))
                mo, d = int(m.group(3)), int(m.group(4))
            elif kind == "r":
                y, mo, d = 2018 + int(m.group(1)), int(m.group(2)), int(m.group(3))
            elif kind == "md":
                y, mo, d = now.year, int(m.group(1)), int(m.group(2))
                if datetime(y, mo, d, tzinfo=JST) > now + timedelta(days=7):
                    y -= 1  # 年の無い「12月28日」を1月に読んだ場合は前年
            else:
                y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
            return datetime(y, mo, d, tzinfo=JST).isoformat(timespec="seconds"), m.group(0)
        except (ValueError, KeyError):
            continue
    return None, ""


class _ListParser(HTMLParser):
    """ブロック要素ごとに「中の文字」と「直下のリンク」を集める。日付はブロックの文字から探す。"""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack, self.blocks, self.skip, self.anchor = [], [], 0, None

    def handle_starttag(self, tag, attrs):
        if tag in SKIP_TAGS:
            self.skip += 1
        elif tag in BLOCK_TAGS:
            # <time datetime> が先に出たブロックの中のブロックは、その日付を引き継ぐ（li > time + div > a の形）
            self.stack.append({"tag": tag, "text": [], "anchors": [], "time": self.stack[-1]["time"] if self.stack else None})
        elif tag == "time" and not self.skip and self.stack:
            m = re.match(r"(\d{4})-(\d{2})-(\d{2})", dict(attrs).get("datetime") or "")
            if m:
                self.stack[-1]["time"] = f"{m.group(1)}-{m.group(2)}-{m.group(3)}T00:00:00+09:00"
        elif tag == "a" and not self.skip:
            href = dict(attrs).get("href") or ""
            self.anchor = {"href": href.strip(), "text": []}

    def handle_endtag(self, tag):
        if tag in SKIP_TAGS:
            self.skip = max(0, self.skip - 1)
        elif tag == "a" and self.anchor is not None:
            if self.stack:
                self.stack[-1]["anchors"].append(self.anchor)
            else:
                self.blocks.append({"text": "".join(self.anchor["text"]), "anchors": [self.anchor]})
            self.anchor = None
        elif tag in BLOCK_TAGS and any(f["tag"] == tag for f in self.stack):
            while self.stack:
                f = self.stack.pop()
                self.blocks.append({"text": "".join(f["text"]), "anchors": f["anchors"], "time": f["time"]})
                if f["tag"] == tag:
                    break

    def handle_data(self, data):
        if self.skip:
            return
        for f in self.stack:
            f["text"].append(data)
        if self.anchor is not None:
            self.anchor["text"].append(data)

    def close(self):
        super().close()
        while self.stack:
            f = self.stack.pop()
            self.blocks.append({"text": "".join(f["text"]), "anchors": f["anchors"], "time": f["time"]})


def decode_html(raw):
    head = raw[:3000].decode("ascii", errors="ignore")
    m = re.search(r'charset=["\']?([A-Za-z0-9_\-]+)', head)
    enc = (m.group(1) if m else "utf-8").lower()
    if enc in ("shift_jis", "shift-jis", "sjis", "x-sjis"):
        enc = "cp932"
    try:
        return raw.decode(enc)
    except (LookupError, UnicodeDecodeError):
        return raw.decode("utf-8", errors="replace")


DEADLINE_RE = re.compile(r"^[\s　]*(?:[（(][^）)]{1,3}[）)])?[\s　]*(?:締切|締め切り|〆切|まで)")


def _pub_date(text, now):
    """text の中の発表日（ISO）と一致した文字列。「12月20日（金）締切」のような締切日は発表日にしない"""
    d, dtext = find_jdate(text, now)
    if d and DEADLINE_RE.match(text[text.find(dtext) + len(dtext):]):
        return None, dtext
    return d, dtext


def fill_url(u, now):
    """URL の {year}/{prev_year}（今年・前年）、{mm}（今月 2 桁）、{ymd}/{prev_ymd}（今日・前日、日本時間 YYYYMMDD）を置き換える"""
    prev = now - timedelta(days=1)
    return (u.replace("{year}", str(now.year)).replace("{prev_year}", str(now.year - 1)).replace("{mm}", f"{now.month:02d}")
             .replace("{ymd}", now.strftime("%Y%m%d")).replace("{prev_ymd}", prev.strftime("%Y%m%d")))


def html_source_urls(src, now):
    """url と alt_urls（予備）を順に。{year} などは fill_url で置き換える"""
    return [fill_url(u, now) for u in [src["url"]] + list(src.get("alt_urls", []))]


def fetch_html_source(src, fetch, now):
    """HTML 型の情報源を、url → alt_urls の順に min_items 件取れるまで試す。
    全部だめなら、いちばん多く取れたページ（無ければ最後に読めたページ）を debug/<key>.html に残して失敗にする。"""
    need = int(src.get("min_items", 1))
    tried, best, sample = [], [], None
    for url in html_source_urls(src, now):
        try:
            raw = fetch(url)
        except Exception as e:
            tried.append(f"{url} → {str(e)[:80]}")
            continue
        entries = parse_html_list(raw, url, now, src.get("link_include"), src.get("title_min", TITLE_MIN))
        tried.append(f"{url} → {len(entries)}件")
        if len(entries) >= need:
            (DEBUG_DIR / f"{src['key']}.html").unlink(missing_ok=True)
            return entries
        if sample is None or len(entries) >= len(best):
            best, sample = entries, (url, raw)
    if sample:
        DEBUG_DIR.mkdir(exist_ok=True)
        text = decode_html(sample[1]) if isinstance(sample[1], bytes) else sample[1]
        note = "\n".join(tried).replace("--", "- -")
        (DEBUG_DIR / f"{src['key']}.html").write_text(
            f"<!-- ichiji: {src['name']} の抽出に失敗したページの写し（自動保存。直ったら消える）\n{note}\n-->\n" + text[:300_000],
            encoding="utf-8")
    raise ValueError(f"日付付きのリンクが{need}件に届かない（{' / '.join(tried)}）。Antigravity のブラウザ収集で補う")


def fetch_feed_source(src, fetch, now=None):
    """RSS 型の情報源を読む。url に加えて extra_urls（日付指定の一覧など）も読み、リンクの重複を除いて合わせる。
    1つも読めなかったときは最後に受け取ったフィードを debug/<key>.xml に残す（直ったら消える）。"""
    now = now or datetime.now(JST)
    urls = [fill_url(u, now) for u in [src["url"]] + list(src.get("extra_urls", []))]
    best, errors, bad_raw = {}, [], None
    for url in urls:
        try:
            raw = fetch(url)
        except Exception as e:
            errors.append(f"{url} → {str(e)[:80]}")
            continue
        try:
            entries = parse_feed(raw)
        except Exception as e:
            errors.append(f"{url} → 読めない（{str(e)[:80]}）")
            bad_raw = raw
            continue
        for e in entries:
            old = best.setdefault(e["link"], e)
            if src.get("link_reused") and (e["published"] or "") > (old["published"] or ""):
                best[e["link"]] = e  # 前の回と今の回が一緒に載っていたら、新しいほう
    out = list(best.values())
    if not out and errors:
        if bad_raw is not None:
            DEBUG_DIR.mkdir(exist_ok=True)
            (DEBUG_DIR / f"{src['key']}.xml").write_bytes(bad_raw[:2_000_000] if isinstance(bad_raw, bytes) else bad_raw.encode("utf-8"))
            raise ValueError(f"フィードを読めない（{' / '.join(errors)}）。元のフィードを ichiji/debug/{src['key']}.xml に保存")
        raise ValueError(" / ".join(errors))
    if errors:
        print(f"[warn] {src['name']}: 一部の URL を読めない（{' / '.join(errors)}）", file=sys.stderr)
    (DEBUG_DIR / f"{src['key']}.xml").unlink(missing_ok=True)
    if src.get("link_include"):  # 行事や広報も混じる配信から、研究成果などの決まった場所の記事だけを採る
        n = len(out)
        out = [e for e in out if re.search(src["link_include"], e["link"])]
        if n and not out:  # 場所の名前が変わったのに気づけるように、失敗として残す
            raise ValueError(f"link_include に合う記事が1件も無い（配信は {n} 件）")
    out.sort(key=lambda e: e["published"] or "", reverse=True)
    return out


TITLE_JUNK_RE = re.compile(r"^[\s　]*(?:[（(][\s　]*[）)]|付け|付)[\s　]*")


def tidy_title(title):
    """一覧ページの見出しに残る「()」（中身の無い分野ラベル）や、日付を外した後の「付け」を除く"""
    prev = None
    while prev != title:
        prev, title = title, TITLE_JUNK_RE.sub("", title, count=1)
    return title


TITLE_MIN = 6  # これより短いリンクの文字（「詳細」「PDF」など）は見出しとみなさない。名前が短い情報源は config.json の title_min で下げる


def parse_html_list(raw, base_url, now, include=None, title_min=TITLE_MIN):
    """新着一覧のHTMLから [{title, link, published, summary}] を作る。
    日付が「リンクと同じブロック」か「直前のブロック（dt→dd 等）」にあるリンクだけを記事とみなす（メニュー等を除くため）。"""
    p = _ListParser()
    p.feed(decode_html(raw) if isinstance(raw, bytes) else raw)
    p.close()
    inc = re.compile(include) if include else None
    out, seen, prev_date = [], set(), None
    future_limit = now + timedelta(days=2)
    for b in p.blocks:
        text = clean_text(b["text"])
        bdate, btext = _pub_date(text, now)
        if not b["anchors"]:
            # 日付だけのブロック（dt や日付のセル）は次のリンクの日付にする。行全体など見出しを含むブロックは引き継がない
            date_only = bdate and len(text.replace(btext, "").strip(" 　()（）[]［］")) <= 4
            prev_date = bdate if date_only else (prev_date if not text else None)
            continue
        for a in b["anchors"]:
            href = a["href"]
            if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
                continue
            link = clean_link(urllib.parse.urljoin(base_url, href))
            if not link.startswith(("http://", "https://")) or link in seen or (inc and not inc.search(link)):
                continue
            atext = clean_text("".join(a["text"]))
            adate, dtext = _pub_date(atext, now)
            date = adate or bdate or prev_date or b.get("time")
            if not date or datetime.fromisoformat(date) > future_limit:  # 締切日・開催日など、発表日でない未来の日付は記事にしない
                continue
            title = atext.replace(dtext, "").strip(" 　:：-－|｜") if adate else atext
            if len(title) < title_min:  # 「詳細」「PDF」などはブロックの文字（日付と短いリンク文字を除く）を見出しにする
                title = text.replace(find_jdate(text, now)[1], "")
                for o in b["anchors"]:
                    ot = clean_text("".join(o["text"]))
                    if ot and len(ot) < title_min:
                        title = title.replace(ot, "")
                title = clean_text(title).strip(" 　:：-－|｜")
            title = tidy_title(re.sub(r"\s*[（(]\s*(PDF|pdf)[^）)]*[）)]\s*$", "", title))
            if len(title) < title_min:
                continue
            seen.add(link)
            out.append({"title": title[:200], "link": link, "published": date, "summary": ""})
        prev_date = None
    return out


# ---------------------------------------------------------------- 分類

def hits(text, words):
    t = text.lower()
    return [w for w in words if w.lower() in t]


def classify(item, source, cfg):
    """キーワード規則で分類する。戻り値: (category, matched_keywords, important_reasons, decided_by)"""
    text = f"{item['title']} {item.get('summary', '')}"
    default = source["default_category"]
    best, best_score, best_hits = default, 0.0, []
    scores = {}
    own = cfg["categories"].get(default, {}).get("isolated")
    # isolated の分類（科学・自然・文化）は、ほかの分類と言葉をやり取りしない。研究の見出しの「銀河の合併」「条件が成立」を企業や法律の話にしないため
    cats = {k: c for k, c in cfg["categories"].items() if k == default or not (own or c.get("isolated"))}
    for key, cat in cats.items():
        h = hits(text, cat["keywords"])
        # 見出しに出た語は本文要約より重く数える
        score = sum(2 if w.lower() in item["title"].lower() else 1 for w in h)
        if score and key == default:
            score += 1  # 同点なら情報源の既定分類を優先
        scores[key] = (score, h)
        if score > best_score:
            best, best_score, best_hits = key, score, h
    decided_by = "rule" if best_score > 0 else "fallback"
    if source.get("title_include"):  # 見出しの条件に合った時点で分類は決まり。要約にある別の語で他の分類へ移さない
        best, best_hits, decided_by = default, scores[default][1], "rule"
    important = []
    for key, cat in cats.items():
        important += hits(item["title"], cat.get("important_keywords", []))
    # 注目キーワード（「集めたい情報」で指定した企業名・テーマ）は分類を問わず⭐にする
    important += [f"注目:{w}" for w in hits(text, cfg.get("watch_keywords", []))]
    # 規制改正の影響チェック用（食品関連の官庁の記事で、表示・添加物・基準値などの語を含むもの）
    rw = cfg.get("regulation_watch") or {}
    if source.get("key") in rw.get("sources", []) and not hits(item["title"], rw.get("exclude", [])):
        important += [f"規制:{w}" for w in hits(text, rw.get("keywords", []))]
    return best, best_hits, sorted(set(important)), decided_by


def is_excluded(item, cfg):
    return bool(hits(item["title"], cfg.get("exclude_keywords", [])))


def call_claude(prompt, schema):
    """Claude Haiku で分類し、JSON文字列を返す。使えない・失敗したら None。"""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("[info] ANTHROPIC_API_KEY が無いためLLM分類は省略", file=sys.stderr)
        return None
    try:
        import anthropic
    except ImportError:
        print("[warn] anthropic パッケージが無いためLLM分類は省略（pip install anthropic）", file=sys.stderr)
        return None
    client = anthropic.Anthropic()
    try:
        resp = client.messages.create(
            model=CLAUDE_MODEL,
            max_tokens=8000,
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": schema}},
            messages=[{"role": "user", "content": prompt}],
        )
    except anthropic.APIStatusError as e:
        print(f"[warn] LLM分類に失敗（HTTP {e.status_code}）。規則の結果を使う", file=sys.stderr)
        return None
    except anthropic.APIConnectionError:
        print("[warn] LLM分類に接続できず。規則の結果を使う", file=sys.stderr)
        return None
    if resp.stop_reason != "end_turn":
        print(f"[warn] LLM分類が途中終了（{resp.stop_reason}）。規則の結果を使う", file=sys.stderr)
        return None
    return next((b.text for b in resp.content if b.type == "text"), None)


def call_gemini(prompt, schema):
    """Gemini Flash で分類し、JSON文字列を返す。使えない・失敗したら None。"""
    if not (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")):
        print("[info] GEMINI_API_KEY が無いためLLM分類は省略", file=sys.stderr)
        return None
    try:
        from google import genai
        from google.genai import types
    except ImportError:
        print("[warn] google-genai パッケージが無いためLLM分類は省略（pip install google-genai）", file=sys.stderr)
        return None
    try:
        client = genai.Client()
        resp = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_json_schema=schema,
                thinking_config=types.ThinkingConfig(thinking_level="LOW"),
                max_output_tokens=8000,
            ),
        )
        return resp.text
    except Exception as e:  # SDKの例外型が版で変わるため広く受ける。規則の結果は残る
        print(f"[warn] LLM分類に失敗（{type(e).__name__}: {str(e)[:120]}）。規則の結果を使う", file=sys.stderr)
        return None


def llm_provider():
    p = os.environ.get("ICHIJI_LLM_PROVIDER", "").strip().lower()
    if p in ("claude", "gemini"):
        return p
    return "gemini" if (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")) else "claude"


def llm_classify(items, cfg):
    """規則で決まらなかった見出しをLLMで分類する（Claude Haiku または Gemini Flash）。
    失敗しても規則の結果を残す。送るのは公開済みの見出しと発表元名だけ。"""
    if not items:
        return 0
    cats = cfg["categories"]
    keys = list(cats)
    batch = items[:LLM_MAX_ITEMS]
    lines = "\n".join(f"{i}: [{it['source']}] {it['title']}" for i, it in enumerate(batch))
    guide = "\n".join(f"- {k}: {c['label']} — {c['description']}" for k, c in cats.items())
    prompt = (
        "次の見出しは政府機関・企業が自ら発表した一次情報です。各見出しを分類してください。\n"
        f"分類:\n{guide}\n- other: どれにも当たらない（イベント告知・事務連絡など）\n\n"
        "important は、法律の成立・施行、業績修正、M&A、リコール、行政処分など"
        "事業や生活への影響が大きいものだけ true にしてください。\n\n"
        f"見出し:\n{lines}"
    )
    schema = {
        "type": "object",
        "properties": {
            "results": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "i": {"type": "integer"},
                        "category": {"type": "string", "enum": keys + ["other"]},
                        "important": {"type": "boolean"},
                    },
                    "required": ["i", "category", "important"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["results"],
        "additionalProperties": False,
    }
    provider = llm_provider()
    text = (call_gemini if provider == "gemini" else call_claude)(prompt, schema)
    if not text:
        return 0
    try:
        results = json.loads(text)["results"]
    except (ValueError, KeyError, TypeError):
        print("[warn] LLM分類の応答を解釈できず。規則の結果を使う", file=sys.stderr)
        return 0
    changed = 0
    for r in results:
        i = r.get("i")
        if not isinstance(i, int) or not 0 <= i < len(batch) or r.get("category") not in keys + ["other"]:
            continue
        it = batch[i]
        if r["category"] == "other":
            it["_drop"] = True
        else:
            it["category"] = r["category"]
        if r.get("important") and not it["important"]:
            it["important"] = True
            it["important_reasons"] = ["LLM判定"]
        it["decided_by"] = f"llm:{provider}"
        changed += 1
    return changed


# ---------------------------------------------------------------- 保存

def load_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def item_id(source_key, link):
    return f"{source_key}-{hashlib.sha1(link.encode('utf-8')).hexdigest()[:16]}"


def other_scheme(link):
    """http と https を入れ替えたリンク。日銀の RSS は、同じ発表のリンクを日によって両方の形で配るため、同じ記事として扱う。"""
    if link.startswith("https://"):
        return "http://" + link[8:]
    return "https://" + link[7:] if link.startswith("http://") else link


def sort_key(it):
    return it.get("published") or it.get("collected_at") or ""


def retention_limit(cfg, key, now):
    days = cfg["categories"][key].get("retention_days", cfg["retention_days"])
    return (now - timedelta(days=days)).isoformat(timespec="seconds")


def prune(items, cfg, key, now):
    limit = retention_limit(cfg, key, now)
    future = (now + timedelta(days=2)).isoformat(timespec="seconds")  # 締切日・開催日を拾った未来の日付は捨てる
    kept = [it for it in items if limit <= sort_key(it) <= future]
    kept.sort(key=sort_key, reverse=True)
    # 件数の上限で消すのは規制ウォッチ以外だけ。規制ウォッチの記事は保存期間（retention_days）いっぱい残す
    # （政策・法令は500件が約2週間分しかなく、論点を抜き出す前に意見募集5件が消えていた。2026-12-22）
    room = cfg["categories"][key].get("max_items", cfg["max_items_per_category"]) - sum(1 for it in kept if is_regulation(it))
    out = []
    for it in kept:
        if not is_regulation(it):
            if room <= 0:
                continue
            room -= 1
        out.append(it)
    return out


def build_digest(store, cfg, now, run_new):
    lines = [
        "# 一次情報ダイジェスト",
        "",
        f"最終更新: {now.strftime('%Y-%m-%d %H:%M')} JST　／　今回の新着 {sum(run_new.values())} 件",
        "",
        "政府機関・企業の発表元から直接集めた情報です。⭐は重要（法律の成立・施行、業績修正、M&A、リコール等）。",
        "",
    ]
    reg = regulation_items(store, now)[:15]
    if reg:
        lines += ["## 規制ウォッチ（食品の表示・添加物・基準値・消費税率などの制度変更。直近14日）", ""]
        lines += [f"- ⭐ {fmt_line(it)}" for it in reg]
        lines.append("")
    second = second_look_items(store, cfg, now)
    if second:
        lines += [f"## 念のため確認（規制の語に当たらなかった食品系の意見募集 {len(second)} 件。直近14日）", ""]
        lines += [f"- {fmt_line(it)}" for it in second]
        lines.append("")
    for key, cat in cfg["categories"].items():
        items = store.get(key, [])
        recent = items[:15]
        important = [it for it in items if it.get("important")][:10]
        lines.append(f"## {cat['label']}（新着 {run_new.get(key, 0)} 件／保存 {len(items)} 件）")
        lines.append("")
        if important:
            lines.append("**重要**")
            lines.append("")
            for it in important:
                lines.append(f"- ⭐ {fmt_line(it)}")
            lines.append("")
        lines.append("**最新**")
        lines.append("")
        if not recent:
            lines.append("- （まだありません）")
        for it in recent:
            mark = "⭐ " if it.get("important") else ""
            lines.append(f"- {mark}{fmt_line(it)}")
        lines.append("")
    return "\n".join(lines)


def merge_schemes(store):
    """リンクの http と https だけが違う保存済みの記事を1件にまとめる（先に集めたほうを残し、⭐はどちらかにあれば残す）。
    消したほうの id は既読（state.json の seen）に残るので、次の収集で戻ることはない。戻り値は変わった分類。"""
    groups = {}
    for k, items in store.items():
        for it in items:
            groups.setdefault((it["id"].rsplit("-", 1)[0], it["link"].split("://", 1)[-1]), []).append((k, it))
    changed = set()
    for rows in groups.values():
        if len(rows) < 2:
            continue
        rows.sort(key=lambda r: r[1].get("collected_at") or "")
        (home, keep), twins = rows[0], rows[1:]
        for k, it in twins:
            if it.get("important"):
                keep["important"] = True
                keep["important_reasons"] = sorted(set((keep.get("important_reasons") or []) + (it.get("important_reasons") or [])))
            store[k] = [x for x in store[k] if x is not it]
            changed.add(k)
        changed.add(home)
    return changed


def is_regulation(it):
    return any(str(r).startswith("規制:") for r in it.get("important_reasons") or [])


def retag_regulation(store, cfg):
    """保存済みの記事にも規制ウォッチの印（規制:<語>）を付け直す（設定を変えた後や、印を付け始める前の記事のため）。
    印を足すだけで外さない。戻り値は変わった分類。"""
    rw = cfg.get("regulation_watch") or {}
    by_name = {s["name"]: s for s in cfg.get("sources", []) if s.get("key") in rw.get("sources", [])}
    changed = set()
    for k, items in store.items():
        for it in items:
            src = by_name.get(it.get("source"))
            if not src:
                continue
            _, _, imp, _ = classify(it, src, cfg)
            new = [r for r in imp if r.startswith("規制:") and r not in (it.get("important_reasons") or [])]
            if new:
                it["important_reasons"] = sorted(set((it.get("important_reasons") or []) + new))
                it["important"] = True
                changed.add(k)
    return changed


def regulation_items(store, now, days=14):
    """規制ウォッチに当たる直近の記事（新しい順）。"""
    since = (now - timedelta(days=days)).strftime("%Y-%m-%d")
    out = [it for items in store.values() for it in items
           if is_regulation(it) and ((it.get("published") or it.get("collected_at") or "")[:10] >= since)]
    return sorted(out, key=sort_key, reverse=True)


def second_look_items(store, cfg, now, days=14):
    """規制の印が付かなかった記事のうち、食品に関わる省庁・部局の意見募集など、人が件名を見ておくもの（新しい順）。
    語のリストに無い規制の見落としに気づくための欄で、印は付けず、論点の抜き出しにも回さない。"""
    rw = cfg.get("regulation_watch") or {}
    sl = rw.get("second_look") or {}
    names = {s["name"] for s in cfg.get("sources", []) if s.get("key") in sl.get("sources", [])}
    since = (now - timedelta(days=days)).strftime("%Y-%m-%d")
    out = [it for items in store.values() for it in items
           if it.get("source") in names and not is_regulation(it)
           and (it.get("published") or it.get("collected_at") or "")[:10] >= since
           and hits(f"{it['title']} {it.get('summary') or ''}", sl.get("words", []))
           and not hits(it["title"], rw.get("exclude", []))]
    return sorted(out, key=sort_key, reverse=True)


def regulation_extra(cfg):
    """規制ウォッチに手で足した記事（ichiji/regulation_extra.json）。id は収集した記事と同じ作り方なので、二重にはならない。"""
    names = {src["key"]: src["name"] for src in cfg.get("sources", [])}
    out = []
    for n, r in enumerate(load_json(REGULATION_EXTRA, {}).get("items", []), 1):
        key, title, link = r.get("source_key"), (r.get("title") or "").strip(), (r.get("link") or "").strip()
        if key not in names or not title or not link.startswith("https://"):
            print(f"[warn] {REGULATION_EXTRA.name} の {n}件目は使えません（source_key・title・link を確認）", file=sys.stderr)
            continue
        out.append({"id": item_id(key, link), "title": title, "link": link, "published": r.get("published") or "",
                    "summary": r.get("summary") or "", "source": names[key], "important_reasons": ["規制:手動で追加"]})
    return out


def write_regulation(store, cfg, now, days=None):
    """規制ウォッチのうち、まだ論点を抜き出していない記事を古い順に ichiji/inbox/regulation.json に書く
    （スキル ichiji-regulation が先頭から読む）。days を省くと、保存している全期間を対象にする。"""
    items = {it["id"]: it for it in regulation_items(store, now, days or cfg["retention_days"])}
    for it in regulation_extra(cfg):
        items.setdefault(it["id"], it)
    done = {p.stem for p in REGULATION_DIR.glob("*.json")}
    rows = [{"id": it["id"], "title": it["title"], "link": it["link"], "published": (it.get("published") or "")[:10],
             "source": it["source"], "summary": it.get("summary") or "",
             "keywords": [str(r)[3:] for r in it.get("important_reasons") or [] if str(r).startswith("規制:")]}
            for it in sorted(items.values(), key=sort_key) if it["id"] not in done]
    path = INBOX_DIR / "regulation.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"規制ウォッチ: 論点の抜き出し待ち {len(rows)} 件（抜き出し済み {len(items) - len(rows)} 件は除く）→ {path}")
    return rows


def fmt_line(it):
    date = (it.get("published") or it.get("collected_at") or "")[:10]
    title = it["title"].replace("[", "［").replace("]", "］")
    return f"{date} [{title}]({it['link']})（{it['source']}）"


# ---------------------------------------------------------------- 本体

def due_sources(cfg, state, now, category=None, force=False):
    out = []
    for src in cfg["sources"]:
        if src.get("enabled", True) is False or src.get("type") == "browser":
            continue  # ブラウザ型はAntigravityのエージェントが集めて --import で渡す（html 型はここで取得する）
        if category and src["default_category"] != category:
            continue
        if not force:
            last = state.get("last_fetch", {}).get(src["key"])
            every = cfg["categories"][src["default_category"]]["every_hours"]
            # 定時実行は数分〜数時間ずれるため、10分の余裕を持たせて判定する
            if last and now - datetime.fromisoformat(last) < timedelta(hours=every) - timedelta(minutes=10):
                continue
        out.append(src)
    return out


def load_import(path, cfg):
    """ブラウザで集めた記事（JSON配列）を情報源ごとにまとめる。
    1件の形式: {"source_key": "stat", "title": "...", "link": "https://...", "published": "2026-12-05", "summary": "..."}"""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    by_key = {s["key"]: s for s in cfg["sources"]}
    grouped, errors = {}, []
    for n, r in enumerate(raw, 1):
        key, title, link = r.get("source_key"), (r.get("title") or "").strip(), (r.get("link") or "").strip()
        if key not in by_key:
            errors.append(f"{n}件目: source_key '{key}' が config.json にありません")
            continue
        if not title or not link.startswith(("http://", "https://")):
            errors.append(f"{n}件目: title か link が不正です")
            continue
        grouped.setdefault(key, []).append({
            "title": clean_text(title), "link": clean_link(link),
            "published": parse_date(r.get("published") or ""), "summary": clean_text(r.get("summary") or "", 200),
        })
    return [(by_key[k], v) for k, v in grouped.items()], errors


def run(args, fetch=http_get, now=None):
    cfg = load_json(CONFIG_PATH, None)
    if cfg is None:
        print("[error] config.json を読めません", file=sys.stderr)
        return 1
    now = now or datetime.now(JST)
    state = load_json(STATE_PATH, {"last_fetch": {}})
    renormed = set()
    store = load_store(cfg, renormed)
    renormed |= merge_schemes(store)
    renormed |= retag_regulation(store, cfg)

    if getattr(args, "review", False):
        return print_review(store, now)
    if getattr(args, "apply_review", None):
        return apply_review(args.apply_review, store, cfg, now, args.dry_run)

    # 保存から間引いた後もフィードに残っている記事を「新着」と誤認しないよう、既読IDは別に持つ
    seen_list = state.get("seen", [])
    stored = {it["id"]: it for items in store.values() for it in items}
    seen = set(seen_list) | set(stored)

    status, batches = {}, []
    if getattr(args, "import_file", None):
        batches, errors = load_import(args.import_file, cfg)
        for e in errors:
            print(f"[warn] 取り込み: {e}", file=sys.stderr)
        if not batches:
            print("[error] 取り込める記事がありません", file=sys.stderr)
            return 1
    else:
        sources = due_sources(cfg, state, now, args.category, args.force)
        if not sources:
            print("期限が来た情報源はありません（--force で全件取得）")
            return 0
        for src in sources:
            try:
                if src.get("type") == "html":
                    entries = fetch_html_source(src, fetch, now)
                else:
                    entries = fetch_feed_source(src, fetch, now)
                batches.append((src, entries))
            except Exception as e:  # 1つの情報源の失敗で全体を止めない
                status[src["key"]] = {"name": src["name"], "ok": False, "error": str(e)[:200]}
                print(f"[warn] {src['name']}: {e}", file=sys.stderr)

    new_items = []
    for src, entries in batches:
        added = skipped = 0
        if src.get("title_strip"):  # 見出しに毎回付く飾り（「[プレスリリース]」「(研究成果)」など）を外す。外すと何も残らないときは、そのまま
            for e in entries:
                e["title"] = re.sub(src["title_strip"], "", e["title"]).strip() or e["title"]
        # 見出しが条件に合う記事だけを採る（告知の多い配信から、流行の調査だけを拾う等）。--import の記事は how を見て選んだものなので、そのまま採る
        if src.get("title_include") and not getattr(args, "import_file", None):
            kept = [e for e in entries if re.search(src["title_include"], e["title"])]
            skipped = len(entries) - len(kept)
            entries = kept
        entries = entries[: src.get("max_items", 40)]
        for e in entries:
            iid, twin = (item_id(src["key"], link) for link in (e["link"], other_scheme(e["link"])))
            day, old = "", None
            if src.get("link_reused") and e["published"]:
                # 毎回同じリンクで公表する情報源（統計など）は、公表日ごとに既読にする。新しい回は、前の回の記事と入れ替える
                day, old = "@" + e["published"][:10], stored.get(iid) or stored.get(twin)
            if iid + day in seen or twin + day in seen:
                continue
            mark = iid + day
            if old:
                if (old["published"] or "")[:10] >= day[1:]:  # link_reused を付ける前に集めた回。外れた後に戻らないように、既読にしておく
                    seen.add(mark)
                    seen_list.append(mark)
                    continue
                iid = old["id"]
            if is_excluded(e, cfg):
                skipped += 1
                continue
            cat, kw, imp, by = classify(e, src, cfg)
            if by == "fallback" and old and old["decided_by"] == "agent" and old["title"] == e["title"]:
                # 名前が同じ統計は、前の回に見直した判定を引き継ぐ（毎月同じものを見直しに回さない）。注目キーワードなどの⭐は、今の設定で付く
                cat, by = old["category"], "agent"
                imp += [r for r in old["important_reasons"] if r == "エージェント判定"]
            if src.get("require_keyword_match") and by == "fallback":
                skipped += 1
                continue
            if e["published"] and e["published"] < retention_limit(cfg, cat, now):
                skipped += 1  # 保存期間より古い記事は取り込まない
                continue
            seen.add(mark)
            seen_list.append(mark)
            new_items.append({
                "id": iid,
                "title": e["title"],
                "link": e["link"],
                "published": e["published"],
                "summary": e["summary"],
                "source": src["name"],
                "source_kind": src["kind"],
                "category": cat,
                "matched_keywords": kw,
                "important": bool(imp),
                "important_reasons": imp,
                "decided_by": by,
                "collected_at": now.isoformat(timespec="seconds"),
            })
            stored[iid] = new_items[-1]
            added += 1
        status[src["key"]] = {"name": src["name"], "ok": True, "fetched": len(entries), "new": added, "skipped": skipped}
        state.setdefault("last_fetch", {})[src["key"]] = now.isoformat(timespec="seconds")

    if args.llm:
        n = llm_classify([it for it in new_items if it["decided_by"] == "fallback"], cfg)
        print(f"LLM分類: {n}件")
    fresh = {it["id"]: it for it in new_items if not it.pop("_drop", False)}
    new_items = list(fresh.values())
    for k, items in store.items():  # 次の回が出た記事は、前の回を外す
        store[k] = [it for it in items if it["id"] not in fresh]
        if len(store[k]) != len(items):
            renormed.add(k)

    run_new = {k: 0 for k in cfg["categories"]}
    for it in new_items:
        store[it["category"]].append(it)
        run_new[it["category"]] += 1
    # link_include を後から付けた情報源は、条件に合わない保存済みの記事も外す
    incs = {f"{src['key']}-": re.compile(src["link_include"]) for src in cfg["sources"] if src.get("link_include")}
    html_keys = [src["key"] for src in cfg["sources"] if src.get("type") == "html"]
    before = {k: len(store[k]) for k in store}
    tidied = set()
    for k in store:
        store[k] = [it for it in store[k]
                    if not any(it.get("id", "").startswith(pre) and not rx.search(it.get("link", "")) for pre, rx in incs.items())]
        for it in store[k]:  # 見出しの整え方を直す前に保存した HTML 型の記事も直す
            if any(it.get("id", "").startswith(f"{key}-") for key in html_keys):
                fixed = tidy_title(it.get("title", ""))
                if fixed != it.get("title") and len(fixed) >= 6:
                    it["title"] = fixed
                    tidied.add(k)
        store[k] = prune(store[k], cfg, k, now)
    state["seen"] = seen_list[-SEEN_LIMIT:]

    ok = sum(1 for s in status.values() if s["ok"])
    print(f"情報源 {ok}/{len(status)} 件成功、新着 {len(new_items)} 件: " +
          ", ".join(f"{cfg['categories'][k]['label']} {v}" for k, v in run_new.items()))

    if args.dry_run:
        for it in new_items[:30]:
            print(f"  [{it['category']}{'⭐' if it['important'] else ''}] {it['title']}（{it['source']}）")
        return 0 if ok else 1

    if ok == 0:
        # 失敗が続く情報源1つだけが期限を迎えた回はエラーにしない（毎時の失敗通知を避ける）
        print("[error] 取得した情報源がすべて失敗。保存しない", file=sys.stderr)
        return 1 if len(status) >= 2 else 0

    changed = {k for k, v in run_new.items() if v} | tidied | renormed | {k for k in store if len(store[k]) != before[k]}
    save_store(store, cfg, now, changed=changed)
    write_json(STATE_PATH, state)
    new_items.sort(key=sort_key, reverse=True)
    write_json(LATEST_PATH, {
        "fetched_at": now.isoformat(timespec="seconds"),
        "sources": status,
        "new_counts": run_new,
        "new_items": new_items[:100],
    })
    if new_items or not DIGEST_PATH.exists():
        DIGEST_PATH.write_text(build_digest(store, cfg, now, run_new) + "\n", encoding="utf-8")
    copy_to_drive(store, cfg)
    return 0


DB_FIELDS = ("published", "category", "important", "source", "title", "link", "matched_keywords", "important_reasons")


def copy_to_drive(store, cfg, target=None):
    """ICHIJI_DRIVE_DIR（Google ドライブの連携フォルダ）があれば、ダイジェストと検索用データベースの写しを置く。
    Claude や操作画面（一次情報センター）が Google Drive 連携から一次情報を引けるようにするため。
    データベースは分類ごとに 1 行 1 記事の JSON（JSON Lines）。拡張子 .txt にして、ドライブの全文検索と
    コネクタの読み取り（text/*）に確実に乗せる。GitHub Actions では未設定なので何もしない。"""
    target = target or os.environ.get("ICHIJI_DRIVE_DIR", "").strip()
    if not target:
        return None
    base = Path(target).expanduser()
    try:
        if DIGEST_PATH.exists():
            dest = base / "ダイジェスト"
            dest.mkdir(parents=True, exist_ok=True)
            (dest / "一次情報ダイジェスト.md").write_text(DIGEST_PATH.read_text(encoding="utf-8"), encoding="utf-8")
        db = base / "データベース"
        db.mkdir(parents=True, exist_ok=True)
        for k in cfg["categories"]:
            rows = [json.dumps({f: it.get(f) for f in DB_FIELDS}, ensure_ascii=False) for it in store.get(k, [])]
            (db / f"一次情報DB-{k}.txt").write_text("\n".join(rows) + ("\n" if rows else ""), encoding="utf-8")
    except OSError as e:
        print(f"[warn] Google ドライブへの写しの保存に失敗: {e}", file=sys.stderr)
        return False
    return True


def load_store(cfg, fixed=None):
    """保存済みの記事を分類ごとに読む。記事の category はファイルの分類に合わせる（見直しで移した記事の食い違いを直す）。
    fixed に集合を渡すと、食い違いを直した分類を入れる（新着が無くても保存し直すため）。"""
    store = {}
    for k in cfg["categories"]:
        items = load_json(DATA_DIR / f"{k}.json", {}).get("items", [])
        for it in items:
            if it.get("category") != k:
                it["category"] = k
                if fixed is not None:
                    fixed.add(k)
        store[k] = items
    return store


def save_store(store, cfg, now, changed):
    DATA_DIR.mkdir(exist_ok=True)
    for k, cat in cfg["categories"].items():
        if k in changed or not (DATA_DIR / f"{k}.json").exists():
            write_json(DATA_DIR / f"{k}.json", {"category": k, "label": cat["label"],
                                                "updated_at": now.isoformat(timespec="seconds"), "items": store[k]})
    items = trivia_items(store, cfg, now)
    if cfg.get("trivia") and load_json(DATA_DIR / "trivia.json", {}).get("items") != items:
        write_json(DATA_DIR / "trivia.json", {"category": "trivia", "label": "豆知識の題材",
                                              "updated_at": now.isoformat(timespec="seconds"), "items": items})


# ---------------------------------------------------------------- 豆知識の題材

TRIVIA_FIELDS = ("id", "title", "link", "published", "summary", "source", "category")


def word_in(text, word):
    """語が文にあるか。カタカナだけの語は、別の語の一部（「メカニズム」のカニ、「コンサル」のサルなど）を拾わない。"""
    if re.fullmatch(r"[ァ-ヴー]+", word):
        return re.search(rf"(?<![ァ-ヴー]){word}(?![ァ-ヴー])", text) is not None
    return word.lower() in text.lower()


def trivia_items(store, cfg, now):
    """豆知識の題材になりそうな記事を、集めた記事から選ぶ（条件は config.json の trivia。見出しだけで選ぶ）。
    topics に書いた順にまとめ、その中は新しい順。複数の機関が発表した同じ成果は、見出しの出だしで見分けて1件にする。"""
    tv = cfg.get("trivia") or {}
    limit = (now - timedelta(days=tv.get("days", 60))).isoformat(timespec="seconds")
    always, sources = tv.get("always", {}), set(tv.get("sources", []))
    groups, starts = {name: [] for name in tv.get("topics", {})}, set()
    for it in sorted((it for items in store.values() for it in items), key=lambda it: (sort_key(it), it["id"]), reverse=True):
        key, title = it["id"].rsplit("-", 1)[0], it["title"]
        if sort_key(it) < limit or hits(title, tv.get("exclude", [])):
            continue
        topic = always.get(key) or next((name for name, words in tv.get("topics", {}).items()
                                         if key in sources and any(word_in(title, w) for w in words)), None)
        start = re.sub(r"[\W_]+", "", title)[:12]
        if topic and start not in starts:
            starts.add(start)
            groups.setdefault(topic, []).append({"topic": topic, **{f: it.get(f) for f in TRIVIA_FIELDS}})
    return [it for items in groups.values() for it in items[:tv.get("max_per_topic", 30)]]


# ---------------------------------------------------------------- エージェントによる見直し

REVIEW_DAYS = 14


def print_review(store, now):
    """規則で分類できなかった（既定分類に入った）直近の記事を JSON で出す。Antigravity のエージェントが判定する。"""
    limit = (now - timedelta(days=REVIEW_DAYS)).isoformat(timespec="seconds")
    rows = [
        {"id": it["id"], "category": k, "source": it["source"], "title": it["title"], "summary": it.get("summary", "")}
        for k, items in store.items() for it in items
        if it.get("decided_by") == "fallback" and (it.get("collected_at") or "") >= limit
    ]
    print(json.dumps(rows, ensure_ascii=False, indent=1))
    print(f"見直し対象 {len(rows)} 件", file=sys.stderr)
    return 0


def apply_review(path, store, cfg, now, dry_run=False):
    """エージェントの判定（JSON配列）を反映する。
    1件の形式: {"id": "...", "category": "policy|product|corporate|stats|safety|trend|science|other", "important": true}
    other は保存から外す。"""
    decisions = json.loads(Path(path).read_text(encoding="utf-8"))
    valid = set(cfg["categories"]) | {"other"}
    where = {it["id"]: (k, it) for k, items in store.items() for it in items}
    moved = dropped = marked = 0
    changed = set()
    for d in decisions:
        cat = d.get("category")
        if d.get("id") not in where or cat not in valid:
            print(f"[warn] 反映できない判定: {d}", file=sys.stderr)
            continue
        old, it = where[d["id"]]
        if cat == "other" and is_regulation(it):
            print(f"[warn] 規制ウォッチの記事は除外しない（分類はそのまま）: {it['title'][:40]}", file=sys.stderr)
            cat = old  # 見直し済みにはする（待ちに残すと、毎日同じ記事を判定することになる）
        store[old].remove(it)
        changed.add(old)
        if cat == "other":
            dropped += 1
            continue
        if d.get("important") and not it.get("important"):
            it["important"] = True
            it["important_reasons"] = ["エージェント判定"]
            marked += 1
        it["decided_by"] = "agent"
        it["category"] = cat
        store[cat].append(it)
        changed.add(cat)
        moved += old != cat
    for k in changed:
        store[k] = prune(store[k], cfg, k, now)
    print(f"判定を反映: 分類変更 {moved} 件、除外 {dropped} 件、重要に変更 {marked} 件")
    if dry_run:
        return 0
    save_store(store, cfg, now, changed)
    DIGEST_PATH.write_text(build_digest(store, cfg, now, {k: 0 for k in cfg["categories"]}) + "\n", encoding="utf-8")
    copy_to_drive(store, cfg)
    return 0


def validate(cfg):
    """config.json の書き間違いを探す。戻り値はエラーの一覧（空なら問題なし）。"""
    errors = []
    cats = cfg.get("categories", {})
    if set(cats) != set(CATEGORIES):
        errors.append(f"categories は {'/'.join(CATEGORIES)} の{len(CATEGORIES)}つにする（今: {sorted(cats)}）")
    for k, c in cats.items():
        for f in ("label", "description", "keywords"):
            if not c.get(f):
                errors.append(f"categories.{k}.{f} が空です")
        if not isinstance(c.get("every_hours", 0), int) or c.get("every_hours", 0) < 1:
            errors.append(f"categories.{k}.every_hours は1以上の整数にする")
    for f in ("watch_keywords", "exclude_keywords", "review_rules"):
        v = cfg.get(f, [])
        if not isinstance(v, list) or not all(isinstance(w, str) and w.strip() for w in v):
            errors.append(f"{f} は空でない文字列のリストにする")
    rw = cfg.get("regulation_watch")
    if rw is not None:
        known = {s.get("key") for s in cfg.get("sources", [])}
        if not isinstance(rw.get("keywords"), list) or not all(isinstance(w, str) and w.strip() for w in rw["keywords"]):
            errors.append("regulation_watch.keywords は空でない文字列のリストにする")
        ex = rw.get("exclude", [])
        if not isinstance(ex, list) or not all(isinstance(w, str) and w.strip() for w in ex):
            errors.append("regulation_watch.exclude は空でない文字列のリストにする")
        for k in rw.get("sources", []):
            if k not in known:
                errors.append(f"regulation_watch.sources の '{k}' が sources にありません")
        sl = rw.get("second_look")
        if sl is not None:
            words = sl.get("words")
            if not isinstance(words, list) or not words or not all(isinstance(w, str) and w.strip() for w in words):
                errors.append("regulation_watch.second_look.words は空でない文字列のリストにする")
            for k in sl.get("sources", []):
                if k not in known:
                    errors.append(f"regulation_watch.second_look.sources の '{k}' が sources にありません")
    tv = cfg.get("trivia")
    if tv is not None:
        known = {s.get("key") for s in cfg.get("sources", [])}
        for k in [*tv.get("sources", []), *tv.get("always", {})]:
            if k not in known:
                errors.append(f"trivia の情報源 '{k}' が sources にありません")
        for name, words in {**tv.get("topics", {}), "exclude": tv.get("exclude", [])}.items():
            if not isinstance(words, list) or not all(isinstance(w, str) and w.strip() for w in words):
                errors.append(f"trivia の {name} は空でない文字列のリストにする")
    keys = set()
    for n, src in enumerate(cfg.get("sources", []), 1):
        label = src.get("key") or f"{n}番目"
        for f in ("key", "name", "kind", "url", "default_category"):
            if not src.get(f):
                errors.append(f"sources[{label}].{f} が空です")
        if src.get("key") in keys:
            errors.append(f"sources の key '{src.get('key')}' が重複しています")
        keys.add(src.get("key"))
        if src.get("default_category") and src["default_category"] not in cats:
            errors.append(f"sources[{label}].default_category '{src['default_category']}' はどの分類でもありません")
        if src.get("url") and not str(src["url"]).startswith(("http://", "https://")):
            errors.append(f"sources[{label}].url が http(s) で始まっていません")
        if src.get("type") not in (None, "browser", "html"):
            errors.append(f"sources[{label}].type は html・browser か、書かない（RSS）のどれか")
        if src.get("type") in ("browser", "html") and not src.get("how"):
            errors.append(f"sources[{label}] はRSSが無いので how（どの欄を読むか。ブラウザ収集の手がかり）を書く")
        for f in ("min_items", "title_min"):
            if f in src and not (isinstance(src[f], int) and src[f] >= 1):
                errors.append(f"sources[{label}].{f} は1以上の整数にしてください")
        if not isinstance(src.get("link_reused", False), bool):
            errors.append(f"sources[{label}].link_reused は true か false にしてください")
        alt = src.get("alt_urls", [])
        if not (isinstance(alt, list) and all(isinstance(u, str) and u.startswith(("http://", "https://")) for u in alt)):
            errors.append(f"sources[{label}].alt_urls は http(s) で始まるURLのリストにしてください")
        for f in ("link_include", "title_include", "title_strip"):
            if src.get(f):
                try:
                    re.compile(src[f])
                except (re.error, TypeError):
                    errors.append(f"sources[{label}].{f} が正規表現として正しくありません")
    return errors


def main(argv=None):
    p = argparse.ArgumentParser(description="一次情報コレクター")
    p.add_argument("--category", choices=list(CATEGORIES))
    p.add_argument("--force", action="store_true", help="更新間隔を無視して取得")
    p.add_argument("--dry-run", action="store_true", help="書き込まずに結果を表示")
    p.add_argument("--llm", action="store_true",
                   help="規則で決まらない見出しをAPIで分類（GEMINI_API_KEY があればGemini、無ければClaude）")
    p.add_argument("--import", dest="import_file", metavar="FILE", help="ブラウザで集めた記事JSONを分類して取り込む")
    p.add_argument("--review", action="store_true", help="規則で決まらなかった直近の記事をJSONで表示")
    p.add_argument("--apply-review", metavar="FILE", help="見直し結果JSONを反映")
    p.add_argument("--validate", action="store_true", help="config.json の書き間違いを調べる")
    p.add_argument("--export", metavar="DIR", help="ダイジェストと検索用データベースを DIR に書き出す（連携フォルダと同じ構成）")
    p.add_argument("--regulation", nargs="?", const=0, type=int, metavar="DAYS",
                   help="規制ウォッチのうち論点を抜き出していない記事を、古い順に ichiji/inbox/regulation.json に書き出す"
                        "（DAYS を付けると直近 DAYS 日だけ。省くと保存している全期間）")
    args = p.parse_args(argv)
    if args.regulation is not None:
        cfg = load_json(CONFIG_PATH, None)
        write_regulation(load_store(cfg), cfg, datetime.now(JST), args.regulation)
        return 0
    if args.export:
        cfg = load_json(CONFIG_PATH, None)
        store = load_store(cfg)
        if not copy_to_drive(store, cfg, args.export):
            print(f"[error] 書き出しに失敗: {args.export}", file=sys.stderr)
            return 1
        n = sum(len(v) for v in store.values())
        print(f"書き出し: {args.export}（記事 {n} 件、ダイジェスト {'あり' if DIGEST_PATH.exists() else 'なし'}）")
        return 0
    if args.validate:
        try:
            cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            print(f"[error] config.json を読めません: {e}", file=sys.stderr)
            return 1
        errors = validate(cfg)
        for e in errors:
            print(f"[error] {e}", file=sys.stderr)
        on = [s for s in cfg["sources"] if s.get("enabled", True) is not False]
        rss = sum(1 for s in on if not s.get("type"))
        htm = sum(1 for s in on if s.get("type") == "html")
        web = sum(1 for s in on if s.get("type") == "browser")
        print(f"config.json: {'問題なし' if not errors else f'{len(errors)}件の誤り'}（RSS {rss} / HTML {htm} / ブラウザ {web} / 注目キーワード {len(cfg.get('watch_keywords', []))}）")
        return 1 if errors else 0
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
