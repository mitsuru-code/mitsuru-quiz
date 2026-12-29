r"""規制改正の影響チェック（段階③ 照合）。PC の中だけで動かす。

ichiji/regulation/<id>.json の影響キー（targets）を、自社の原材料DB（CSV）の原材料名・アレルゲン欄と照らし、
要確認リストを PC の出力先フォルダ（W: など）に CSV で書く。

- 照合は文字列の一致だけで行い、AI モデルは使わない（実データを外部のサービスに送らないため）
- 実データ（コード・原材料名・ファイル名）は出力先フォルダの CSV にだけ書く。画面と記録には件数しか出さない
- 出力先がこのリポジトリの中なら止まる（リポジトリは公開）
- 設定（実データの場所）は ichiji/impact/local.json（git の対象外）か、環境変数 ICHIJI_IMPACT_CONFIG で指定したファイル

使い方:
  python ichiji/impact/match.py --init "W:\...\*原材料DB\原材料DB.csv" --out "W:\...\規制影響チェック_コンビニ"
                                                # 最初に1回。原材料DBを探し、列を見出しで確かめて local.json を作る
  python ichiji/impact/match.py                 # 直近60日の規制と、経過措置が続いている規制で照合
  python ichiji/impact/match.py --breakdown     # 規制ごと・影響キーごとの件数も表示（実データは出さない）
  python ichiji/impact/match.py --unmatched     # どの影響キーにも当たらなかった原材料の一覧も、出力先に書く（見落としを目で確かめる用）
  python ichiji/impact/match.py --days 365      # 期間を変える
  python ichiji/impact/match.py --dry-run       # 書き出さずに件数だけ表示
"""
import argparse
import csv
import glob
import json
import os
import re
import sys
import unicodedata
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
REGULATION_DIR = HERE.parent / "regulation"
SYNONYMS_PATH = HERE / "synonyms.json"
LOCAL_CONFIG = HERE / "local.json"
JST = timezone(timedelta(hours=9))
MIN_TERM = 2          # 部分一致に使う語の最短の長さ（「乳」が「乳化剤」に当たるのを防ぐ。1文字の語は、辞書の one_char の字のほかは、欄の区切りごとの完全一致だけで使う）
SEP = re.compile(r"[\s、,，。・/／:：;；+＋&＆()（）\[\]［］「」]+")
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
SMALL_KANA = str.maketrans("ァィゥェォッャュョヮ", "アイウエオツヤユヨワ")
DECIDED = ("公布", "施行", "通知・Q&A")   # 決まった規制。経過措置などの期日が来るまで、公布が古くても使う（案や会議は期間だけで選ぶ）
CROP = "規格基準"      # 残留農薬など、作物そのものの基準。原材料名で当たった行だけを並べ、アレルゲン欄だけの一致は品目ごとに1行へまとめる
OTHERS = "ソノ他ノ"     # 「その他の〜」とまとめた品目。中に入る食品名が辞書に無いと、名前では照合できない
NO_KEY_NOTE = "（影響キーなし。原材料では照合できないので、商品の表示で確認）"
NOT_MATCHED_NOTE = "（照合していない。この品目に入る食品名が辞書に無い）"
ALLOWED_DIVISIONS = {"コンビニ事業"}   # 今はコンビニ事業だけ（スーパー事業は照合先が未登録）
# 原材料DB.csv の列を見つける手がかり（空白を除いた見出しに対する正規表現）。必須は name と allergen
HEADERS = {"code": ("コード", r"コード$"), "name": ("原材料名", r"^原材料名"), "allergen": ("アレルゲン", r"アレルゲン"),
           "source": ("ソース", r"^ソース"), "updated": ("最終更新日", r"最終更新")}


def norm(s):
    """全角・半角、大文字・小文字、ひらがな・カタカナ、小さい字（ッ・ャ など）、のばす棒、空白の書き方の違いをならす。"""
    s = unicodedata.normalize("NFKC", str(s or "")).lower()
    s = "".join(chr(ord(c) + 0x60) if "ぁ" <= c <= "ゖ" else c for c in s).translate(SMALL_KANA)  # ひらがな→カタカナ
    return "".join(re.sub(r"(?<=[ァ-ヺー])[-‐‑–—−]", "ー", s).split())


def load_config(path=None):
    path = Path(path or os.environ.get("ICHIJI_IMPACT_CONFIG") or LOCAL_CONFIG)
    if not path.exists():
        raise SystemExit(f"[error] 設定ファイルがありません: {path}（match.py --init で作る。ichiji/impact/README.md）")
    return check_config(json.loads(path.read_text(encoding="utf-8")))


def check_config(cfg):
    for f in ("division", "db_csv", "columns", "out_dir"):
        if not cfg.get(f):
            raise SystemExit(f"[error] 設定の {f} が空です")
    if cfg["division"] not in ALLOWED_DIVISIONS:
        raise SystemExit(f"[error] 事業区分 '{cfg['division']}' はまだ対象外です（対象: {'・'.join(sorted(ALLOWED_DIVISIONS))}）")
    out = Path(cfg["out_dir"]).resolve()
    if out == REPO or REPO in out.parents:
        raise SystemExit("[error] 出力先がリポジトリの中です。実データを公開リポジトリに置かないため止めます")
    return cfg


def init_config(db_pattern, out_dir, path=None):
    """原材料DB.csv を探し（* を使える）、見出しから列を決めて設定を書く。画面には場所や見出しの原文を出さない。"""
    path = Path(path or os.environ.get("ICHIJI_IMPACT_CONFIG") or LOCAL_CONFIG)
    found = glob.glob(db_pattern)
    if len(found) != 1:
        raise SystemExit(f"[error] 原材料DB が {len(found)} 件見つかりました（ちょうど1件になる指定にする。0件ならドライブの接続を確認）")
    if not Path(out_dir).parent.is_dir():
        raise SystemExit("[error] 出力先の1つ上のフォルダがありません（--out を確認）")
    rows = enc = None
    for enc in ("utf-8-sig", "cp932"):
        try:
            with open(found[0], encoding=enc, newline="") as f:
                rows = list(csv.reader(f))
            break
        except UnicodeDecodeError:
            continue
    if not rows:
        raise SystemExit("[error] 原材料DB を読めません（文字コードが UTF-8・Shift_JIS のどちらでもないか、空です）")
    columns, status = {}, []
    for key, (label, rx) in HEADERS.items():
        at = [i for i, h in enumerate(rows[0], 1) if re.search(rx, "".join(str(h).split()))]
        if len(at) == 1:
            columns[key] = at[0]
        status.append(f"{label}={'%d列目' % at[0] if len(at) == 1 else '見つからない' if not at else '候補が%d列' % len(at)}")
    if "name" not in columns or "allergen" not in columns:
        raise SystemExit("[error] 必要な列を決められません: " + "・".join(status))
    cfg = check_config({"division": "コンビニ事業", "db_csv": found[0], "encoding": enc, "columns": columns, "out_dir": str(out_dir)})
    if path.exists():  # 前の設定は残す（local*.json はすべて git の対象外）
        path.replace(path.with_name(f"{path.stem}.{datetime.now(JST).strftime('%Y%m%d-%H%M%S')}.json"))
    path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"設定を作りました（{cfg['division']}）: 原材料DB {len(rows) - 1} 行・{len(rows[0])} 列、" + "・".join(status))
    return cfg


def load_words(path=SYNONYMS_PATH):
    """照合に使う言葉の辞書。同じものの別の書き方・その品目に入る食品名・字は含むが別のもの・部分一致に使ってよい1文字。"""
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    groups, label = {}, {}
    for g in d.get("groups", []):
        for t in g:
            groups.setdefault(norm(t), set()).update(map(norm, g))
    for t in [*(t for g in d.get("groups", []) for t in g), *(t for ts in d.get("members", {}).values() for t in ts)]:
        label.setdefault(norm(t), t)   # 一覧に書くときの、ならす前の書き方
    members, nots = ({norm(k): [norm(v) for v in vs] for k, vs in d.get(f, {}).items()} for f in ("members", "not"))
    return {"groups": groups, "members": members, "not": nots, "one_char": set(map(norm, d.get("one_char", []))), "label": label}


def next_date(reg, today):
    """施行・適用の欄で、これから来るいちばん近い日付。決まっていない規制（案など）は空。"""
    days = DATE.findall(reg.get("effective") or "") if reg.get("stage") in DECIDED else []
    return min((d for d in days if d >= today), default="")


def load_regulations(days, now, reg_dir=None):
    """関係度 高・中 のうち、直近 days 日に出たものと、決まった規制で effective の最後の日付がまだ来ていないもの。次の期日が近い順。"""
    reg_dir = REGULATION_DIR if reg_dir is None else reg_dir
    since, today = (now - timedelta(days=days)).strftime("%Y-%m-%d"), now.strftime("%Y-%m-%d")
    regs = []
    for p in sorted(Path(reg_dir).glob("*.json")):
        r = json.loads(p.read_text(encoding="utf-8"))
        r["next_date"] = next_date(r, today)
        if r.get("relevance") in ("高", "中") and ((r.get("published") or "") >= since or r["next_date"]):
            regs.append(r)
    return sorted(regs, key=lambda r: r["next_date"] or "9999")


def key_names(target):
    """影響キーの名前と、かっこの注（「（玄米をいう。）」など）を除いた名前。"""
    name = norm(target.get("name"))
    return {name, re.sub(r"\(.*\)", "", name)} - {""}


def terms_for(target, words):
    """その影響キーで探す語。名前と別名、その別の書き方、その品目に入る食品名。"""
    def widen(terms):
        return terms.union(*(words["groups"].get(t, ()) for t in terms))
    terms = widen(key_names(target) | {norm(a) for a in target.get("aliases", [])} - {""})
    return sorted(widen(terms | {w for t in terms for w in words["members"].get(t, ())}))


def read_db(cfg):
    cols = cfg["columns"]
    with open(cfg["db_csv"], encoding=cfg.get("encoding", "utf-8-sig"), newline="") as f:
        rows = list(csv.reader(f))
    header, body = rows[0], rows[1:]

    def col(row, key):
        i = cols.get(key)
        return row[i - 1] if i and i - 1 < len(row) else ""
    return header, [{"line": n, "code": col(r, "code"), "name": col(r, "name"), "allergen": col(r, "allergen"),
                     "source": col(r, "source"), "updated": col(r, "updated")} for n, r in enumerate(body, 2)]


def found(terms, text, tokens, words, key_nots=()):
    """欄の中で当たった語。「字は含むが別のもの」は、その部分を除いてから比べる。"""
    hit = []
    for w in terms:
        rest = text if len(w) >= MIN_TERM or w in words["one_char"] else ""
        if w in rest:
            for other in (*words["not"].get(w, ()), *key_nots):
                rest = rest.replace(other, "、")
        if w in tokens or w in rest:
            hit.append(w)
    return hit


def reg_row(reg, target=None):
    target = target or {}
    return {"regulation_id": reg["id"], "regulation_title": reg.get("title", ""), "next_date": reg.get("next_date", ""),
            "effective": reg.get("effective", ""), "target": target.get("name", ""), "detail": target.get("detail", "")}


def match(regs, db_rows, words):
    """戻り値: (1行ずつの一致, まとめた品目, 照合していない品目)。一致は実データを含むので、出力先の CSV にだけ書く。"""
    hits, grouped, skipped = [], [], []
    texts = [[(norm(row[f]), set(map(norm, SEP.split(row[f])))) for f in ("name", "allergen")] for row in db_rows]
    for r in regs:
        for t in r.get("targets") or []:
            terms, only_allergen = terms_for(t, words), 0
            label = {norm(x): x for x in [t.get("name") or "", *t.get("aliases", [])]} | words["label"]
            if all(w.startswith(OTHERS) for w in terms):
                skipped.append((r, t))
                continue
            key_nots = [other for k in sorted(key_names(t)) for other in words["not"].get(k, ())]
            for row, (name, allergen) in zip(db_rows, texts):
                fields = [("原材料名", found(terms, *name, words, key_nots)), ("アレルゲン", found(terms, *allergen, words, key_nots))]
                if t.get("type") == CROP and fields[1][1] and not fields[0][1]:
                    only_allergen += 1   # 小麦・大豆などは、含む原材料が全部当たって一覧が埋まるので数だけにする
                    continue
                if t.get("type") == "アレルゲン":
                    fields.reverse()
                field, matched = next((f for f in fields if f[1]), ("", []))
                if matched:
                    hits.append({**reg_row(r, t), "matched": "／".join(label.get(w, w) for w in matched), "field": field, "db_line": row["line"], "code": row["code"],
                                 "material": row["name"], "source": row["source"], "updated": row["updated"]})
            if only_allergen:
                grouped.append((r, t, only_allergen))
    return hits, grouped, skipped


COLUMNS = [("regulation_id", "規制ID"), ("regulation_title", "規制の見出し"), ("next_date", "次の期日"), ("effective", "施行・適用"),
           ("target", "影響キー"), ("detail", "内容"), ("matched", "一致した語"), ("field", "一致した欄"), ("db_line", "DBの行番号"),
           ("code", "コード"), ("material", "原材料名"), ("source", "元の規格書"), ("updated", "最終更新日")]


def write_csv(cfg, now, name, rows):
    out = Path(cfg["out_dir"])
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{name}_{cfg['division']}_{now.strftime('%Y%m%d-%H%M')}.csv"
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows(rows)
    return path


def write_hits(hits, cfg, now, no_keys=(), grouped=(), skipped=()):
    """一致のあとに、1行ずつは出さないもの（まとめた品目・照合していない品目・影響キーの無い規制）も1件ずつ書く。黙って落とさない。"""
    rows = [*hits, *({**reg_row(r, t), "field": f"アレルゲン欄だけ（{n} 行をまとめた）"} for r, t, n in grouped),
            *({**reg_row(r, t), "field": NOT_MATCHED_NOTE} for r, t in skipped), *({**reg_row(r), "target": NO_KEY_NOTE} for r in no_keys)]
    return write_csv(cfg, now, "要確認リスト", [[j for _, j in COLUMNS] + ["確認結果（担当者が記入: 影響あり／なし／要調査）", "確認者", "確認日"],
                                          *([row.get(k, "") for k, _ in COLUMNS] + ["", "", ""] for row in rows)])


def write_unmatched(db_rows, hits, cfg, now):
    """どの影響キーにも原材料名で当たらなかった行。作物なのにここにあれば、辞書に一般名が足りない。"""
    done = {h["db_line"] for h in hits}
    rest = [r for r in db_rows if r["line"] not in done]
    return len(rest), write_csv(cfg, now, "当たらなかった原材料", [["DBの行番号", "コード", "原材料名", "アレルゲン", "元の規格書"],
                                                       *([r["line"], r["code"], r["name"], r["allergen"], r["source"]] for r in rest)])


def breakdown(regs, hits, grouped, skipped):
    """規制ごと・影響キーごとの件数。出すのは規制の見出し・影響キー・辞書の語（どれも公開情報）と件数だけで、原材料DBの中身は出さない。"""
    out = ["内訳（件数だけ。次の期日が近い順。［ ］は当たった語）"]
    for n, r in enumerate(regs, 1):
        mine = [h for h in hits if h["regulation_id"] == r["id"]]
        total = f"{len(mine)} 件（{len({h['db_line'] for h in mine})} 行）" if r.get("targets") else "商品の表示で確認（影響キーなし）"
        title = r.get("title", "")
        out.append(f"{n}. {title if len(title) <= 50 else title[:49] + '…'}｜{r.get('stage') or '段階なし'}｜次の期日 {r.get('next_date') or 'なし'}｜{total}")
        for name, count in Counter(h["target"] for h in mine).most_common():
            terms = Counter(w for h in mine if h["target"] == name for w in h["matched"].split("／"))
            out.append(f"   {name} {count}［" + "・".join(f"{w} {c}" for w, c in terms.most_common()) + "］")
        for label, names in (("アレルゲン欄だけで当たり、1行にまとめた", [f"{t['name']} {c} 行" for x, t, c in grouped if x["id"] == r["id"]]),
                             ("照合していない", [t["name"] for x, t in skipped if x["id"] == r["id"]])):
            if names:
                out.append(f"   {label}: " + "・".join(names))
    return "\n".join(out)


def main(argv=None):
    p = argparse.ArgumentParser(description="規制改正の影響チェック（照合）。PC の中だけで動かす")
    p.add_argument("--days", type=int, default=60, help="何日前までの規制の論点を使うか（既定60）")
    p.add_argument("--config", help="設定ファイル（既定 ichiji/impact/local.json）")
    p.add_argument("--dry-run", action="store_true", help="書き出さずに件数だけ表示")
    p.add_argument("--unmatched", action="store_true", help="どの影響キーにも当たらなかった原材料の一覧も、出力先に書く（見落としを目で確かめる用）")
    p.add_argument("--breakdown", action="store_true", help="規制ごと・影響キーごとの件数も表示（原材料名などの実データは出さない）")
    p.add_argument("--init", metavar="DB_CSV", help="原材料DB.csv の場所（* を使える）から設定ファイルを作って終わる。--out と一緒に使う")
    p.add_argument("--out", metavar="DIR", help="要確認リストの出力先（--init のときだけ）")
    args = p.parse_args(argv)
    if args.init:
        if not args.out:
            p.error("--init には --out（要確認リストの出力先）も付ける")
        init_config(args.init, args.out, args.config)
        return 0
    cfg = load_config(args.config)
    now = datetime.now(JST)
    regs = load_regulations(args.days, now)
    _, rows = read_db(cfg)
    hits, grouped, skipped = match(regs, rows, load_words())
    no_keys = [r for r in regs if not r.get("targets")]
    keys = sum(len(r.get("targets") or []) for r in regs)
    hit_lines = len({h["db_line"] for h in hits})
    # 画面と記録には件数だけを出す（原材料名・コード・ファイル名は出さない）
    print(f"照合（{cfg['division']}）: 規制 {len(regs)} 件・影響キー {keys} 個 × 原材料DB {len(rows)} 行 → 要確認 {len(hits)} 件（{hit_lines} 行）・商品の表示で確認する規制 {len(no_keys)} 件"
          + (f"・アレルゲン欄だけで当たり、1行にまとめた品目 {len(grouped)} 個" if grouped else "")
          + (f"・辞書に食品名が無く、照合していない品目 {len(skipped)} 個" if skipped else ""))
    if args.breakdown:
        print(breakdown(regs, hits, grouped, skipped))
    if args.dry_run:
        return 0
    if hits or no_keys or grouped or skipped:
        print(f"要確認リストを出力先に書きました（{write_hits(hits, cfg, now, no_keys, grouped, skipped).name}）")
    if args.unmatched:
        count, path = write_unmatched(rows, hits, cfg, now)
        print(f"当たらなかった原材料 {count} 行の一覧も書きました（{path.name}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
