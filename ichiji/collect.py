"""
一次情報コレクター。政府機関・企業発表・適時開示のRSSを定期的に集め、5つの分類に振り分けて保存する。

  分類: policy(政策・法令) / product(新商品・サービス) / corporate(企業情報・決算IR)
        / stats(統計・経済指標) / safety(安全・リスク・行政処分)

GitHub Actions から毎時実行される（.github/workflows/ichiji-collect.yml）。
分類ごとに更新間隔（config.json の every_hours）を持ち、期限が来た情報源だけ取りに行く。

出力（変更があればワークフローがコミットする）:
  ichiji/data/<分類>.json  分類ごとの蓄積（新しい順。retention_days / max_items_per_category で間引く）
  ichiji/latest.json       直近の実行結果（情報源ごとの成否・今回の新着）
  ichiji/digest.md         スマホで読む用の要約（分類ごとの重要・新着）
  ichiji/state.json        情報源ごとの最終取得時刻

分類はキーワード規則で行う。規則で決まらなかったものだけ、--llm 指定かつ ANTHROPIC_API_KEY
がある場合に Claude Haiku で判定する（見出しのみ送信。既定はオフ）。

使い方:
  python ichiji/collect.py                 # 期限が来た情報源だけ取得
  python ichiji/collect.py --force         # 全情報源を取得
  python ichiji/collect.py --category safety --force   # 1分類の情報源だけ取得
  python ichiji/collect.py --dry-run       # 取得・分類するが書き込まない
  python ichiji/collect.py --llm           # 規則で決まらない見出しをHaikuで分類
"""
import argparse
import hashlib
import html
import json
import os
import re
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent
CONFIG_PATH = BASE / "config.json"
DATA_DIR = BASE / "data"
STATE_PATH = BASE / "state.json"
LATEST_PATH = BASE / "latest.json"
DIGEST_PATH = BASE / "digest.md"

JST = timezone(timedelta(hours=9))
UA = "Mozilla/5.0 (primary-source collector; RSS reader)"
DROP_PARAMS = {"utm_source", "utm_medium", "utm_campaign", "utm_content", "utm_term", "source"}
LLM_MODEL = "claude-haiku-5-5"  # 定期処理なのでモデルIDは固定。変更時は試験セットで比較してから
SEEN_LIMIT = 8000                # 既読IDの保持件数（TDnetは1日数百件出るため数日分）
LLM_MAX_ITEMS = 60               # 1回の実行でHaikuに送る見出しの上限（費用の上限）


# ---------------------------------------------------------------- 取得・解析

def http_get(url, timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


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
    return urllib.parse.urlunsplit((p.scheme, p.netloc, p.path, urllib.parse.urlencode(q), ""))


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


def parse_feed(raw):
    """RSS 1.0 / RSS 2.0 / Atom を共通形式 [{title, link, published, summary}] にする。"""
    root = ET.fromstring(decode_xml(raw))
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
    for key, cat in cfg["categories"].items():
        h = hits(text, cat["keywords"])
        # 見出しに出た語は本文要約より重く数える
        score = sum(2 if w.lower() in item["title"].lower() else 1 for w in h)
        if score and key == default:
            score += 1  # 同点なら情報源の既定分類を優先
        scores[key] = (score, h)
        if score > best_score:
            best, best_score, best_hits = key, score, h
    decided_by = "rule" if best_score > 0 else "fallback"
    important = []
    for key, cat in cfg["categories"].items():
        important += hits(item["title"], cat.get("important_keywords", []))
    return best, best_hits, sorted(set(important)), decided_by


def is_excluded(item, cfg):
    return bool(hits(item["title"], cfg.get("exclude_keywords", [])))


def llm_classify(items, cfg):
    """規則で決まらなかった見出しを Claude Haiku で分類する。失敗しても規則の結果を残す。"""
    if not items:
        return 0
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("[info] ANTHROPIC_API_KEY が無いためLLM分類は省略", file=sys.stderr)
        return 0
    try:
        import anthropic
    except ImportError:
        print("[warn] anthropic パッケージが無いためLLM分類は省略（pip install anthropic）", file=sys.stderr)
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
    client = anthropic.Anthropic()
    try:
        resp = client.messages.create(
            model=LLM_MODEL,
            max_tokens=8000,
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": schema}},
            messages=[{"role": "user", "content": prompt}],
        )
    except anthropic.APIStatusError as e:
        print(f"[warn] LLM分類に失敗（HTTP {e.status_code}）。規則の結果を使う", file=sys.stderr)
        return 0
    except anthropic.APIConnectionError:
        print("[warn] LLM分類に接続できず。規則の結果を使う", file=sys.stderr)
        return 0
    if resp.stop_reason != "end_turn":
        print(f"[warn] LLM分類が途中終了（{resp.stop_reason}）。規則の結果を使う", file=sys.stderr)
        return 0
    text = next((b.text for b in resp.content if b.type == "text"), "")
    try:
        results = json.loads(text)["results"]
    except (ValueError, KeyError):
        print("[warn] LLM分類の応答を解釈できず。規則の結果を使う", file=sys.stderr)
        return 0
    changed = 0
    for r in results:
        i = r.get("i")
        if not isinstance(i, int) or not 0 <= i < len(batch):
            continue
        it = batch[i]
        if r["category"] == "other":
            it["_drop"] = True
        else:
            it["category"] = r["category"]
        if r["important"] and not it["important"]:
            it["important"] = True
            it["important_reasons"] = ["LLM判定"]
        it["decided_by"] = "llm"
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


def sort_key(it):
    return it.get("published") or it.get("collected_at") or ""


def retention_limit(cfg, key, now):
    days = cfg["categories"][key].get("retention_days", cfg["retention_days"])
    return (now - timedelta(days=days)).isoformat(timespec="seconds")


def prune(items, cfg, key, now):
    limit = retention_limit(cfg, key, now)
    kept = [it for it in items if sort_key(it) >= limit]
    kept.sort(key=sort_key, reverse=True)
    return kept[: cfg["categories"][key].get("max_items", cfg["max_items_per_category"])]


def build_digest(store, cfg, now, run_new):
    lines = [
        "# 一次情報ダイジェスト",
        "",
        f"最終更新: {now.strftime('%Y-%m-%d %H:%M')} JST　／　今回の新着 {sum(run_new.values())} 件",
        "",
        "政府機関・企業の発表元から直接集めた情報です。⭐は重要（法律の成立・施行、業績修正、M&A、リコール等）。",
        "",
    ]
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


def fmt_line(it):
    date = (it.get("published") or it.get("collected_at") or "")[:10]
    title = it["title"].replace("[", "［").replace("]", "］")
    return f"{date} [{title}]({it['link']})（{it['source']}）"


# ---------------------------------------------------------------- 本体

def due_sources(cfg, state, now, category=None, force=False):
    out = []
    for src in cfg["sources"]:
        if src.get("enabled", True) is False:
            continue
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


def run(args, fetch=http_get, now=None):
    cfg = load_json(CONFIG_PATH, None)
    if cfg is None:
        print("[error] config.json を読めません", file=sys.stderr)
        return 1
    now = now or datetime.now(JST)
    state = load_json(STATE_PATH, {"last_fetch": {}})
    store = {k: load_json(DATA_DIR / f"{k}.json", {}).get("items", []) for k in cfg["categories"]}
    # 保存から間引いた後もフィードに残っている記事を「新着」と誤認しないよう、既読IDは別に持つ
    seen_list = state.get("seen", [])
    seen = set(seen_list) | {it["id"] for items in store.values() for it in items}

    sources = due_sources(cfg, state, now, args.category, args.force)
    if not sources:
        print("期限が来た情報源はありません（--force で全件取得）")
        return 0

    status, new_items = {}, []
    for src in sources:
        try:
            entries = parse_feed(fetch(src["url"]))
        except Exception as e:  # 1つの情報源の失敗で全体を止めない
            status[src["key"]] = {"name": src["name"], "ok": False, "error": str(e)[:200]}
            print(f"[warn] {src['name']}: {e}", file=sys.stderr)
            continue
        entries = entries[: src.get("max_items", 40)]
        added = skipped = 0
        for e in entries:
            iid = item_id(src["key"], e["link"])
            if iid in seen:
                continue
            if is_excluded(e, cfg):
                skipped += 1
                continue
            cat, kw, imp, by = classify(e, src, cfg)
            if src.get("require_keyword_match") and by == "fallback":
                skipped += 1
                continue
            if e["published"] and e["published"] < retention_limit(cfg, cat, now):
                skipped += 1  # 保存期間より古い記事は取り込まない
                continue
            seen.add(iid)
            seen_list.append(iid)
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
            added += 1
        status[src["key"]] = {"name": src["name"], "ok": True, "fetched": len(entries), "new": added, "skipped": skipped}
        state.setdefault("last_fetch", {})[src["key"]] = now.isoformat(timespec="seconds")

    if args.llm:
        n = llm_classify([it for it in new_items if it["decided_by"] == "fallback"], cfg)
        print(f"LLM分類: {n}件")
    new_items = [it for it in new_items if not it.pop("_drop", False)]

    run_new = {k: 0 for k in cfg["categories"]}
    for it in new_items:
        store[it["category"]].append(it)
        run_new[it["category"]] += 1
    for k in store:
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

    DATA_DIR.mkdir(exist_ok=True)
    for k, cat in cfg["categories"].items():
        if run_new[k] or not (DATA_DIR / f"{k}.json").exists():
            write_json(DATA_DIR / f"{k}.json", {"category": k, "label": cat["label"],
                                                "updated_at": now.isoformat(timespec="seconds"), "items": store[k]})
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
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description="一次情報コレクター")
    p.add_argument("--category", choices=["policy", "product", "corporate", "stats", "safety"])
    p.add_argument("--force", action="store_true", help="更新間隔を無視して取得")
    p.add_argument("--dry-run", action="store_true", help="書き込まずに結果を表示")
    p.add_argument("--llm", action="store_true", help="規則で決まらない見出しをClaude Haikuで分類")
    return run(p.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
