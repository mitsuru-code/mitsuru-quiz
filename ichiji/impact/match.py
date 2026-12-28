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
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
REGULATION_DIR = HERE.parent / "regulation"
SYNONYMS_PATH = HERE / "synonyms.json"
LOCAL_CONFIG = HERE / "local.json"
JST = timezone(timedelta(hours=9))
MIN_TERM = 2          # 部分一致に使う語の最短の長さ（「乳」が「乳化剤」に当たるのを防ぐ。1文字の語はアレルゲン欄の区切りごとの完全一致だけで使う）
SEP = re.compile(r"[、,，・/／()（）\[\]［］「」]+")
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
DECIDED = ("公布", "施行", "通知・Q&A")   # 決まった規制。経過措置などの期日が来るまで、公布が古くても使う（案や会議は期間だけで選ぶ）
CROP = "規格基準"      # 残留農薬など、作物そのものの基準。原材料名で当たった行だけを並べ、アレルゲン欄だけの一致は品目ごとに1行へまとめる
NO_KEY_NOTE = "（影響キーなし。原材料では照合できないので、商品の表示で確認）"
ALLOWED_DIVISIONS = {"コンビニ事業"}   # 今はコンビニ事業だけ（スーパー事業は照合先が未登録）
# 原材料DB.csv の列を見つける手がかり（空白を除いた見出しに対する正規表現）。必須は name と allergen
HEADERS = {"code": ("コード", r"コード$"), "name": ("原材料名", r"^原材料名"), "allergen": ("アレルゲン", r"アレルゲン"),
           "source": ("ソース", r"^ソース"), "updated": ("最終更新日", r"最終更新")}


def norm(s):
    """全角・半角、大文字・小文字、ひらがな・カタカナ、空白の違いをならす。"""
    s = unicodedata.normalize("NFKC", str(s or "")).lower()
    s = "".join(chr(ord(c) + 0x60) if "ぁ" <= c <= "ゖ" else c for c in s)  # ひらがな→カタカナ
    return "".join(s.split())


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


def load_synonyms(path=SYNONYMS_PATH):
    groups = json.loads(Path(path).read_text(encoding="utf-8")).get("groups", [])
    index = {}
    for g in groups:
        terms = {norm(t) for t in g if norm(t)}
        for t in terms:
            index.setdefault(t, set()).update(terms)
    return index


def load_nots(path=SYNONYMS_PATH):
    """語ごとの「字は含むが別のもの」（もも → 鶏もも、ぶどう → ぶどう糖 など）。"""
    nots = json.loads(Path(path).read_text(encoding="utf-8")).get("not", {})
    return {norm(k): [norm(v) for v in vs] for k, vs in nots.items()}


def load_regulations(days, now, reg_dir=None):
    """関係度 高・中 のうち、直近 days 日に出たものと、決まった規制で effective の最後の日付がまだ来ていないもの。"""
    reg_dir = REGULATION_DIR if reg_dir is None else reg_dir
    since, today = (now - timedelta(days=days)).strftime("%Y-%m-%d"), now.strftime("%Y-%m-%d")
    regs = []
    for p in sorted(Path(reg_dir).glob("*.json")):
        r = json.loads(p.read_text(encoding="utf-8"))
        ongoing = r.get("stage") in DECIDED and max(DATE.findall(r.get("effective") or ""), default="") >= today
        if r.get("relevance") in ("高", "中") and ((r.get("published") or "") >= since or ongoing):
            regs.append(r)
    return regs


def terms_for(target, synonyms):
    terms = {norm(target.get("name"))} | {norm(a) for a in target.get("aliases", [])}
    for t in list(terms):
        terms |= synonyms.get(t, set())
    return sorted(t for t in terms if t)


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


def found(terms, text, tokens, nots):
    """欄の中で当たった語。「字は含むが別のもの」は、その部分を除いてから比べる。"""
    hit = []
    for w in terms:
        rest = text
        for other in nots.get(w, ()):
            rest = rest.replace(other, "、")
        if w in tokens or (len(w) >= MIN_TERM and w in rest):
            hit.append(w)
    return hit


def match(regs, db_rows, synonyms, nots=None):
    """戻り値: (1行ずつの一致, まとめた品目)。一致は実データを含むので、出力先の CSV にだけ書く。"""
    hits, grouped, nots = [], [], nots or {}
    texts = [(norm(row["name"]), norm(row["allergen"])) for row in db_rows]
    for r in regs:
        for t in r.get("targets") or []:
            terms, only_allergen = terms_for(t, synonyms), 0
            for row, (name, allergen) in zip(db_rows, texts):
                fields = [("原材料名", found(terms, name, (), nots)),
                          ("アレルゲン", found(terms, allergen, set(SEP.split(allergen)), nots))]
                if t.get("type") == CROP and fields[1][1] and not fields[0][1]:
                    only_allergen += 1   # 小麦・大豆などは、含む原材料が全部当たって一覧が埋まるので数だけにする
                    continue
                if t.get("type") == "アレルゲン":
                    fields.reverse()
                field, words = next((f for f in fields if f[1]), ("", []))
                if words:
                    hits.append({"regulation_id": r["id"], "regulation_title": r.get("title", ""),
                                 "effective": r.get("effective", ""), "target": t.get("name", ""),
                                 "detail": t.get("detail", ""), "matched": "／".join(words), "field": field,
                                 "db_line": row["line"], "code": row["code"], "material": row["name"],
                                 "source": row["source"], "updated": row["updated"]})
            if only_allergen:
                grouped.append((r, t, only_allergen))
    return hits, grouped


COLUMNS = [("regulation_id", "規制ID"), ("regulation_title", "規制の見出し"), ("effective", "施行・適用"),
           ("target", "影響キー"), ("detail", "内容"), ("matched", "一致した語"), ("field", "一致した欄"), ("db_line", "DBの行番号"),
           ("code", "コード"), ("material", "原材料名"), ("source", "元の規格書"), ("updated", "最終更新日")]


def write_hits(hits, cfg, now, no_keys=(), grouped=()):
    out = Path(cfg["out_dir"])
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"要確認リスト_{cfg['division']}_{now.strftime('%Y%m%d-%H%M')}.csv"
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow([j for _, j in COLUMNS] + ["確認結果（担当者が記入: 影響あり／なし／要調査）", "確認者", "確認日"])
        for h in hits:
            w.writerow([h[k] for k, _ in COLUMNS] + ["", "", ""])
        for r, t, n in grouped:
            row = [r["id"], r.get("title", ""), r.get("effective", ""), t.get("name", ""), t.get("detail", ""), "",
                   f"アレルゲン欄だけ（{n} 行をまとめた）"]
            w.writerow(row + [""] * (len(COLUMNS) + 3 - len(row)))
        for r in no_keys:  # 表示の決まりの廃止など、名前で照らせない規制も黙って落とさない
            row = [r["id"], r.get("title", ""), r.get("effective", ""), NO_KEY_NOTE]
            w.writerow(row + [""] * (len(COLUMNS) + 3 - len(row)))
    return path


def main(argv=None):
    p = argparse.ArgumentParser(description="規制改正の影響チェック（照合）。PC の中だけで動かす")
    p.add_argument("--days", type=int, default=60, help="何日前までの規制の論点を使うか（既定60）")
    p.add_argument("--config", help="設定ファイル（既定 ichiji/impact/local.json）")
    p.add_argument("--dry-run", action="store_true", help="書き出さずに件数だけ表示")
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
    hits, grouped = match(regs, rows, load_synonyms(), load_nots())
    no_keys = [r for r in regs if not r.get("targets")]
    keys = sum(len(r.get("targets") or []) for r in regs)
    hit_lines = len({h["db_line"] for h in hits})
    # 画面と記録には件数だけを出す（原材料名・コード・ファイル名は出さない）
    print(f"照合（{cfg['division']}）: 規制 {len(regs)} 件・影響キー {keys} 個 × 原材料DB {len(rows)} 行 → 要確認 {len(hits)} 件（{hit_lines} 行）・商品の表示で確認する規制 {len(no_keys)} 件"
          + (f"・アレルゲン欄だけで当たり、1行にまとめた品目 {len(grouped)} 個" if grouped else ""))
    if args.dry_run or not (hits or no_keys or grouped):
        return 0
    path = write_hits(hits, cfg, now, no_keys, grouped)
    print(f"要確認リストを出力先に書きました（{path.name}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
