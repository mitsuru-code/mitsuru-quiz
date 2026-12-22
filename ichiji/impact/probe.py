"""規格書（xlsm・xlsx）の作りを調べる。PC の中だけで動かす。

次の段階（添加物・原材料の内訳まで照合する）のために、「原材料名」「添加物」などの見出しが、何枚目のシートのどのセルにあるかを数える。

- 規格書の値・ファイル名・シート名の原文は、画面にも記録にも出さない。出すのは、下の WORDS・SHEET_WORDS に書いた一般的な語、
  セルの位置、件数だけ
- AI モデルに規格書を開かせずに作りを知るための道具（モデルに読ませることが、実データの外部送信に当たるため）
- 規格書は読むだけ。標準ライブラリだけで動く

使い方:
  python ichiji/impact/probe.py                 # 原材料DBの「ソース」欄に書かれた規格書を、原材料DBのフォルダの中から探して全件調べる
  python ichiji/impact/probe.py --dir "フォルダ"  # フォルダを指定して、その中の規格書を全件調べる
"""
import argparse
import re
import statistics
import sys
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parent))
from match import load_config, norm, read_db  # noqa: E402

# 探す見出し（一般的な語だけ。長い語を先に当てる）
WORDS = ["食品添加物", "添加物", "原材料名", "原材料", "原料名", "配合割合", "配合", "構成原料", "内訳", "用途名", "物質名", "使用基準",
         "特定原材料", "アレルゲン", "アレルギー", "コンタミネーション", "原料原産地", "原産地", "原産国", "製造国",
         "遺伝子組換え", "一括表示", "表示名称", "栄養成分", "キャリーオーバー", "加工助剤"]
SHEET_WORDS = ["規格書", "原材料", "原料", "配合", "添加物", "アレルゲン", "アレルギー", "栄養成分", "製造工程", "工程", "表紙", "入力",
               "記入例", "記入", "一覧", "包材", "微生物", "検査", "写真", "表示", "商品", "製品", "別紙", "改訂", "履歴", "リスト", "シート"]
MAX_HEADER_LEN = 20    # これより長いセルは見出しではなく文章とみなす
LOOK_BELOW = 30        # 見出しの下を何行見るか
TOP_LAYOUTS = 3        # 作りの型を何種まで出すか（多い順）
TOP_CELLS = 2          # 1つの見出しについて、位置を何か所まで出すか
MIN_SHARE = 0.2        # その型の規格書の2割以上で同じ位置にあるものだけ出す
NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships"}
M = "{%s}" % NS["m"]


def mask(name):
    """シート名は一般的な語だけを残し、ほかは＊にする（取引先名や製品名が入っていることがあるため）。"""
    out, i, name = [], 0, norm(name)
    words = sorted((norm(w) for w in SHEET_WORDS), key=len, reverse=True)
    while i < len(name):
        w = next((w for w in words if name.startswith(w, i)), None)
        if w:
            out.append(w)
        elif not out or out[-1] != "＊":
            out.append("＊")
        i += len(w) if w else 1
    return "".join(out)


def text_of(el):
    """ふりがな（rPh）を除いた文字列。"""
    return "".join(t.text or "" for r in el.iter() if r.tag in (M + "si", M + "is", M + "r") for t in r.findall(M + "t"))


def read_book(path):
    """[(シート名, {(行, 列の文字): 文字列})] を返す。"""
    with zipfile.ZipFile(path) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            shared = [text_of(si) for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall(M + "si")]
        rels = {r.get("Id"): r.get("Target") for r in ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))}
        book = []
        for sh in ET.fromstring(z.read("xl/workbook.xml")).find(M + "sheets"):
            target = rels.get(sh.get("{%s}id" % NS["r"]), "")
            target = target.lstrip("/") if target.startswith("/") else "xl/" + target
            cells = {}
            if "worksheets/" in target and target in z.namelist():
                for c in ET.fromstring(z.read(target)).iter(M + "c"):
                    kind, v = c.get("t"), c.find(M + "v")
                    if kind == "s" and v is not None and v.text:
                        val = shared[int(v.text)]
                    elif kind == "inlineStr" and c.find(M + "is") is not None:
                        val = text_of(c.find(M + "is"))
                    else:
                        val = v.text if v is not None else ""
                    at = re.fullmatch(r"([A-Z]+)(\d+)", c.get("r") or "")
                    if at and val and str(val).strip():
                        cells[(int(at.group(2)), at.group(1))] = str(val)
            book.append((sh.get("name") or "", cells))
    return book


def headers_in(cells):
    """{見出し語: [(行, 列, 下に値がある行数)]}。値そのものは返さない。"""
    words = sorted(WORDS, key=len, reverse=True)
    found = defaultdict(list)
    for (row, col), val in cells.items():
        text = norm(val)
        if len(text) > MAX_HEADER_LEN:
            continue
        w = next((w for w in words if norm(w) in text), None)
        if w:
            below = sum(1 for n in range(row + 1, row + 1 + LOOK_BELOW) if (n, col) in cells)
            found[w].append((row, col, below))
    return found


def spec_files(folder):
    return sorted(f for f in Path(folder).rglob("*") if f.suffix.lower() in (".xlsm", ".xlsx") and not f.name.startswith("~$"))


def linked_files(cfg):
    """原材料DBの各行の「ソース」欄から、元の規格書のファイルを探す。戻り値: (見つかったファイル, 対応の件数の説明)。"""
    by_name = defaultdict(list)
    for f in spec_files(Path(cfg["db_csv"]).parent):
        by_name[norm(f.name)].append(f)
        by_name[norm(f.stem)].append(f)  # 「ソース」欄に拡張子が無い場合
    rows = read_db(cfg)[1]
    found, none, many = [], 0, 0
    for r in rows:
        at = by_name.get(norm(re.split(r"[\\/]", r["source"].strip())[-1])) if r["source"].strip() else None
        if not at:
            none += 1
            continue
        many += len(at) > 1
        found.append(max(at, key=lambda f: f.stat().st_mtime))  # 同じ名前が複数あれば、新しいほう
    files = sorted(set(found))
    return files, f"原材料DB {len(rows)} 行のうち、元の規格書が見つかった {len(found)} 行・見つからない {none} 行・同じ名前が複数 {many} 行"


def survey(files):
    """規格書を全件読み、作りの型ごとに見出しの位置を数える。"""
    layouts, spots, failed = Counter(), defaultdict(lambda: defaultdict(list)), Counter()
    for n, f in enumerate(files, 1):
        if n % 100 == 0:
            print(f"{n}/{len(files)} 件", file=sys.stderr, flush=True)
        try:
            book = read_book(f)
        except zipfile.BadZipFile:
            failed["暗号化または古い形式"] += 1
            continue
        except Exception as e:  # 1件の読み取り失敗で全体を止めない（例外の本文には場所や名前が入り得るので種類だけ数える）
            failed[type(e).__name__] += 1
            continue
        layout = tuple(mask(name) for name, _ in book)
        layouts[layout] += 1
        for sheet, (_, cells) in enumerate(book, 1):
            for w, at in headers_in(cells).items():
                for row, col, below in at:
                    spots[layout][(w, sheet, f"{col}{row}")].append(below)
    return layouts, spots, failed


def report(files, layouts, spots, failed):
    total = sum(layouts.values())
    lines = [f"規格書 {len(files)} 件（読めた {total}・読めない {sum(failed.values())}"
             + (f"［{'・'.join(f'{k} {v}' for k, v in failed.most_common())}］" if failed else "") + f"）、作りの型 {len(layouts)} 種"]
    for i, (layout, n) in enumerate(layouts.most_common(TOP_LAYOUTS), 1):
        lines.append(f"■型{i}: {n} 件、シート {len(layout)} 枚［{'｜'.join(layout)}］")
        by_word = defaultdict(list)
        for (w, sheet, cell), below in spots[layout].items():
            if len(below) >= n * MIN_SHARE:
                by_word[w].append((len(below), sheet, cell, below))
        for w in WORDS:
            top = sorted(by_word.get(w, []), key=lambda x: (-x[0], x[1], x[2]))[:TOP_CELLS]
            if top:
                lines.append(f"  {w}: " + "、".join(
                    f"シート{sheet}の{cell}＝{cnt}件（下に値 {sum(1 for b in below if b)}件・中央値{int(statistics.median(below))}行）"
                    for cnt, sheet, cell, below in top))
    rest = total - sum(n for _, n in layouts.most_common(TOP_LAYOUTS))
    if rest:
        lines.append(f"■ほかの型: 合わせて {rest} 件")
    return lines


def main(argv=None):
    p = argparse.ArgumentParser(description="規格書の作り（見出しの位置）を調べる。値は出さない。PC の中だけで動かす")
    p.add_argument("--config", help="設定ファイル（既定 ichiji/impact/local.json）")
    p.add_argument("--dir", help="規格書のフォルダ（省くと、原材料DBの「ソース」欄に書かれた規格書）")
    args = p.parse_args(argv)
    if args.dir:
        files = spec_files(args.dir)
    else:
        files, note = linked_files(load_config(args.config))
        print(note)
    if not files:
        print("[error] 規格書（xlsm・xlsx）が見つかりません（--dir でフォルダを指定する）", file=sys.stderr)
        return 1
    print("\n".join(report(files, *survey(files))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
