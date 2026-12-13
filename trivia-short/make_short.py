# -*- coding: utf-8 -*-
"""豆知識15秒ショート動画（1回に日本語3本＋英語1本）: 原稿の検査 → 書き出し → 動画の検査 → 配置 → 豆知識帳に書くJSONの作成
使い方:
  原稿の名前: YYYY-MM-DD-1.json〜-3.json（日本語）／YYYY-MM-DD-en.json（英語）。同じ日にもう一度作るときは -4〜-6／-en2。番号なしは12/14までの旧形式
  python make_short.py check  scripts/YYYY-MM-DD-1.json   原稿だけ検査（出典の引用が実際のページにあるかも確認）
  python make_short.py render scripts/YYYY-MM-DD-1.json   検査→書き出し→動画の検査→配置→db/YYYY-MM-DD-1.json を作成
終了コード 0=OK / 1=NG（NGのときは何も配置しない）"""
import glob, html, json, os, re, shutil, subprocess, sys, time, urllib.request
sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__)); VG = os.environ.get("TRIVIA_VG", "C:/VideoGen/trivia")   # 環境変数はクラウド（GitHub）で動かすとき用
CUT = os.environ.get("KINKUMA_CUT", "C:/VideoGen/gif/hamster/cut"); DRIVE = os.environ.get("TRIVIA_DRIVE", "G:/マイドライブ")
BAN = ["絶対", "バズ", "確実に", "最強", "圧倒的", "裏ワザ", "9割が知らない", "返信で", "リプ", "いいね", "リポスト", "拡散", "シェアして", "フォロー", "保存して", "仕立て"]
BAN_EN = r"\b(like if|rt if|retweet|repost|follow (me|us|for)|share (this|if|with)|bookmark|save (this|it)|let me know|tell me|comment below|in the comments|reply|drop (a|your)|did you know|guaranteed|viral)\b"
JA = re.compile(r"[ぁ-ヿ一-鿿]")
KEY = re.compile(r"^(\d{4}-\d\d-\d\d)(?:-(\d+|en\d*))?$")
KINKUMA = ("exactly one Kinkuma hamster, a solid cream-colored pet hamster. Its whole body, including the top of the head, the forehead, the back and the cheeks, is one uniform light cream to pale honey color; "
           "only the belly and muzzle are a slightly whiter cream. No stripes, no darker patch or line on the head, no spots. Round mochi-like body, shiny black eyes, pink ears, nose and paws")
Z = str.maketrans("０１２３４５６７８９，．", "0123456789,.")
norm = lambda s: re.sub(r"\s+", "", s.translate(Z))
ng, notes = [], []

def page_text(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}); b = urllib.request.urlopen(req, timeout=40).read()
    for e in ("utf-8", "cp932", "euc_jp"):
        try: t = b.decode(e); break
        except UnicodeDecodeError: t = b.decode("utf-8", "ignore")
    return norm(html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"(?s)<(script|style).*?</\1>", "", t))))

def check(s, key, date, en):
    f = lambda ok, msg: ok or ng.append(msg)
    f(s.get("date") == date, f"date がファイル名と違う: {s.get('date')} / {date}")
    f(("en" if en else "") == s.get("lang", ""), "英語の原稿（-en）は lang を \"en\" に、日本語は空にする")
    for k in ("theme", "topic", "label", "credit", "title", "hook", "post", "field"): f(str(s.get(k, "")).strip(), f"{k} が空")
    sc = s.get("scenes", []); f(len(sc) == 3, f"場面は3つ（今 {len(sc)}）"); f(abs(sum(x.get("secs", 0) for x in sc)-15) < 1e-6, "場面の秒数の合計が15でない")
    poses = {os.path.basename(p)[:-4] for p in glob.glob(CUT+"/*.png")}
    for i, x in enumerate(sc, 1):
        f(re.match(r"[depq]\d\d$", x.get("pose", "")) and x["pose"] in poses, f"場面{i}: pose は d・e・p・q で始まる既存の絵だけ（{x.get('pose')}）")
        f(x.get("emoji") or x.get("big"), f"場面{i}: emoji か big が必要"); f(str(x.get("imageScene", "")).strip(), f"場面{i}: imageScene（英語）が空")
        for y in x.get("say", []):
            if en: f(not JA.search(y["voice"]+"".join(y["caps"])) and not re.search(r"\d", y["voice"]), f"場面{i}: 英語版の読み上げは英語だけ・数字は英単語で書く: {y['voice']}")
            else: f(not re.search(r"[A-Za-z0-9０-９]", y["voice"]), f"場面{i}: 読み上げ文に英数字（読みをかなか漢数字で書く）: {y['voice']}")
            for c in y["caps"]: f(all(len(l.replace("*", "")) <= (18 if en else 10) for l in c.split("/")), f"場面{i}: 字幕は1行{18 if en else 10}字まで: {c}")
    post = s.get("post", ""); body = post+"".join(y["voice"]+"".join(y["caps"]) for x in sc for y in x.get("say", []))+s.get("title", "")+s.get("hook", "")
    f((200 <= len(post) <= 900) if en else (100 <= len(post) <= 400), f"投稿文は{'200〜900' if en else '100〜400'}字（今 {len(post)}）")
    if en: f(not JA.search(post), "英語の投稿文に日本語が混ざっている（日本の言葉はローマ字＋英語の説明）"); f(not re.search(BAN_EN, body, re.I), "反応のお願い・誇張などの英語（BAN_EN）")
    for w in BAN: f(w not in body, f"使わない言葉: {w}")
    f(not re.search(r"[？?]", post.split("\n")[0]), "投稿文の1行目は問いかけでなく事実で言い切る"); f(("Source:" if en else "出典：") in post, "投稿文に「出典：」（英語は Source:）がない"); f("http" not in post and "#" not in post, "投稿文にURL・ハッシュタグ")
    src = s.get("sources", []); f(src, "sources が空"); okq = 0; qs = ""
    for x in src:
        q = norm(x.get("quote", "")); qs += q
        if len(q) < 15: ng.append(f"引用が短い: {x.get('url')}"); continue
        try: hit = q in page_text(x["url"])
        except Exception as e: ng.append(f"出典を開けない: {x.get('url')} {e}"); continue
        okq += hit; f(hit, f"引用がページに見つからない: {x['url']} 「{x['quote'][:30]}…」")
    calc = norm(s.get("calc", ""))
    for n in set(re.findall(r"\d[\d,.]*", re.sub(r"※.*", "", post.translate(Z)))): n = n.rstrip(",."); f(n in qs or n in calc, f"投稿文の数字 {n} が出典の引用にも calc にもない")
    for p in glob.glob(HERE+"/scripts/*.json"):
        if os.path.basename(p)[:-5] != key and "_bak_" not in p:
            o = json.load(open(p, encoding="utf-8"))
            f(norm(o["topic"]) != norm(s["topic"]) and o["theme"] != s["theme"], f"題材が過去・同じ回と同じ: {os.path.basename(p)}")
            f([x["pose"] for x in o["scenes"]] != [x["pose"] for x in sc], f"絵の組み合わせが {os.path.basename(p)} と同じ")
    notes.append(f"引用の照合 {okq}/{len(src)}件")

def prompts(s):
    return [f"Vertical 9:16, photorealistic, cinematic, shallow depth of field. {x['imageScene'].strip().rstrip('.')}. The main character is {KINKUMA}. "
            f"Keep the bottom third simple and empty for subtitles. Soft warm light, rich colors. No text, letters, numbers or logos anywhere."
            + ("" if i == 0 else " Use the attached first image as reference: keep exactly the same hamster, fur color, lighting and style.") for i, x in enumerate(s["scenes"])]

def main():
    mode, path = sys.argv[1], sys.argv[2]; s = json.load(open(path, encoding="utf-8")); key = os.path.basename(path)[:-5]; m = KEY.match(key)
    if not m: print("check_short: NG 原稿の名前は YYYY-MM-DD-1.json〜 か YYYY-MM-DD-en.json"); return 1
    date, no = m.group(1), m.group(2) or ""; en = no.startswith("en"); num = int(no) if no.isdigit() else 4 if en else 0
    check(s, key, date, en)
    if ng: print("\n".join("NG "+x for x in ng)); print(f"check_short: NG {len(ng)}件"); return 1
    print("原稿 OK", *notes)
    folder = f"{DRIVE}/豆知識素材/{'ショート' if no else '夜ショート'}_{key}"; work = folder if os.path.isdir(folder) else f"{HERE}/work/{key}"; os.makedirs(work, exist_ok=True)
    s.setdefault("out", "out.mp4"); s.setdefault("rate", 1.15); s.setdefault("credit_secs", 4); s.setdefault("theme_no", 0)
    cfg = dict(s, theme=(int(date.replace("-", ""))+num*2) % 7); json.dump(cfg, open(work+"/join30.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    if mode == "check":
        r = subprocess.run([sys.executable, VG+"/join30.py", work, "--preview", "0,2,4.5,6,8,9.5,11,13,14.9"], capture_output=True, text=True, encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        print(r.stdout, r.stderr[-800:]); print("check_short: "+("OK" if r.returncode == 0 else {2: "NG 声が場面からはみ出している"}.get(r.returncode, "NG 確認画像を作れない"))+f" 確認画像 {work}/preview.png"); return int(r.returncode != 0)
    tmp = f"{HERE}/work/{key}.mp4"; os.makedirs(HERE+"/work", exist_ok=True)
    if os.path.exists(tmp): os.replace(tmp, tmp[:-4]+"_old.mp4")
    r = subprocess.run([sys.executable, VG+"/join30.py", work, "--out", tmp], capture_output=True, text=True, encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    print(r.stdout)
    if r.returncode: print(r.stderr[-800:]); print("check_short: NG 書き出し失敗"); return 1
    import imageio_ffmpeg
    e = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-i", tmp, "-af", "volumedetect", "-f", "null", "-"], capture_output=True).stderr.decode("utf8", "ignore")
    dur = re.search(r"Duration: 00:00:(\d+\.\d+)", e); vol = re.search(r"mean_volume: (-?[\d.]+)", e)
    if not (dur and abs(float(dur.group(1))-15) < 0.1 and "1080x1920" in e and vol and float(vol.group(1)) > -30): print("check_short: NG 動画の長さ・大きさ・音量", dur and dur.group(1), vol and vol.group(1)); return 1
    name = f"{key}_{'' if no else '夜_'}{re.sub(r'[\\/:*?<>|\"\s]', '', s['theme'])[:24]}.mp4"; dst = f"{DRIVE}/豆知識動画/{name}"
    if not os.path.isdir(DRIVE): print("check_short: NG Googleドライブが見えない（動画は "+tmp+"）"); return 1
    if os.path.exists(dst): shutil.copy2(dst, dst[:-4]+time.strftime("_bak_%Y%m%d_%H%M%S.mp4"))
    shutil.copyfile(tmp, dst); os.makedirs(folder, exist_ok=True); json.dump(cfg, open(folder+"/join30.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    ps = prompts(s)
    open(folder+"/画像の指示文.txt", "w", encoding="utf-8").write("実写風にしたいときだけ使う。Geminiで1枚ずつ作り、1.png・2.png・3.png の名前でこのフォルダに入れて「つないで」と伝える。\n2枚目と3枚目は、できた1枚目を添付して作る。\n\n"+"\n\n".join(f"【{i}枚目】\n{p}" for i, p in enumerate(ps, 1))+"\n")
    chk = f"check_short: OK（15.0秒・1080x1920・{notes[-1]}）"; now = int(time.time()*1000)
    srcs = [{"title": x["title"], "url": x["url"], "media": x["media"], "date": "", "trust": True} for x in {y["url"]: y for y in reversed(s["sources"])}.values()][::-1]   # 同じページは1回だけ
    voice = [y["voice"] for x in s["scenes"] for y in x["say"]]
    short = dict(key=key, lang="en" if en else "", date=date, theme=s["theme"], text=s["post"], file=name, narration=voice, imagePrompts=ps, sources=srcs, quotes=[x["quote"] for x in s["sources"]], check=chk, createdAt=now)
    tid = "short-"+key
    tri = dict(id=tid, batch=tid, title=s["title"], hook=s["hook"], conclusion=s["title"], lines=[l for l in s["post"].split("\n") if l.strip() and "出典：" not in l and not l.startswith("Source:") and not l.startswith("※")][1:], topic=s["topic"], subject=s["topic"], theme=s["theme"], keyword=s["theme"],
               facts=s.get("facts") or [x["quote"] for x in s["sources"]], genre=s.get("genre", "歴史"), field=s["field"], angle="", calc=s.get("calc", ""), question="", quiz="", lang="en" if en else "", pasted=False, sources=srcs, slot="video" if no else "evening", planDate=date, source="pc", xUsed=False, createdAt=now)
    os.makedirs(HERE+"/db", exist_ok=True)
    json.dump([{"op": "set", "path": "shorts/"+key, "data": short}, {"op": "set", "path": "trivia/"+tid, "data": tri}], open(f"{HERE}/db/{key}.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("動画:", dst); print("豆知識帳に書くJSON:", f"{HERE}/db/{key}.json"); print(chk); return 0
sys.exit(main())
