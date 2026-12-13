# クラウド（GitHub Actions）用の入口。PC版と同じ make_short.py を使う
#   check : 新しい・変わった原稿を全部検査し、NGなら results/<番号>.json に理由を書く
#   render: 検査を通った原稿を1本ずつ書き出し、Googleドライブへ置き、豆知識帳に書く中身(db)を results に残す
# results の status: ng=原稿を直す／checked=書き出し待ち／ok=完成／error=仕組みの失敗
import glob, hashlib, json, os, subprocess, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); W = HERE+"/_work"; CUT = W+"/cut"; DRIVE = W+"/drive"; R = "gdrive:"
ENV = {**os.environ, "TRIVIA_VG": HERE, "KINKUMA_CUT": CUT, "TRIVIA_DRIVE": DRIVE, "PYTHONIOENCODING": "utf-8"}
sys.stdout.reconfigure(encoding="utf-8")
for d in (CUT, DRIVE+"/豆知識素材", DRIVE+"/豆知識動画", HERE+"/results"): os.makedirs(d, exist_ok=True)
rc = lambda *a: subprocess.run(["rclone", *a], capture_output=True, text=True)
rp = lambda k: f"{HERE}/results/{k}.json"
sha = lambda p: hashlib.sha1(open(p, "rb").read().replace(b"\r\n", b"\n")).hexdigest()
def save(k, p, status, **kw):
    json.dump(dict(key=k, sha=sha(p), status=status, at=int(time.time()*1000), **kw), open(rp(k), "w", encoding="utf-8"), ensure_ascii=False, indent=1); print(k, status, kw.get("log", ""))
def todo(states):
    for p in sorted(glob.glob(HERE+"/scripts/*.json")):
        k = os.path.basename(p)[:-5]; r = json.load(open(rp(k), encoding="utf-8")) if os.path.exists(rp(k)) else {}
        if r.get("sha") != sha(p) or r.get("status") in states: yield k, p
def make(mode, p):
    r = subprocess.run([sys.executable, HERE+"/make_short.py", mode, p], env=ENV, capture_output=True, text=True, encoding="utf-8")
    return r.returncode, [l for l in (r.stdout+"\n"+r.stderr[-600:]).split("\n") if l.strip()]
folder = lambda k: ("ショート_" if len(k) > 10 else "夜ショート_")+k

def main():
    mode = sys.argv[1]; jobs = list(todo(("error",) if mode == "check" else ("checked",)))
    if not jobs: print("対象なし"); return 0
    if len(os.listdir(CUT)) < 50:
        a = rc("copy", R+"豆知識素材/_キンクマ絵", CUT)
        if a.returncode or len(os.listdir(CUT)) < 50:
            for k, p in jobs: save(k, p, "error", log=["Googleドライブからキンクマの絵を取れない（接続の期限切れの可能性）"])
            return 1
    bad = 0
    for k, p in jobs:
        try:
            loc = f"{DRIVE}/豆知識素材/{folder(k)}"; os.makedirs(loc, exist_ok=True)
            for e in ("png", "jpg", "jpeg", "webp", "mp4"):   # 実写風の差し替え画像（人が Drive に置いたもの）
                rc("copy", f"{R}豆知識素材/{folder(k)}", loc, "--include", f"/[123].{e}")
            if mode == "check":
                try: code, log = make("check", p)
                except Exception as e: code, log = 1, [str(e)[:300]]
                ng = [l for l in log if l.startswith("NG") or "★" in l or "check_short: NG" in l]
                save(k, p, "checked" if code == 0 else "ng", log=[] if code == 0 else (ng or log[-6:])); continue
            code, log = make("render", p)
            if code: raise RuntimeError("\n".join(log[-6:]))
            db = json.load(open(f"{HERE}/db/{k}.json", encoding="utf-8")); name = db[0]["data"]["file"]; dst = R+"豆知識動画/"
            if rc("lsf", dst+name).stdout.strip(): rc("moveto", dst+name, dst+name[:-4]+time.strftime("_bak_%Y%m%d_%H%M%S.mp4"))
            for a, b in ((f"{DRIVE}/豆知識動画/{name}", dst+name), (loc+"/画像の指示文.txt", f"{R}豆知識素材/{folder(k)}/画像の指示文.txt"), (loc+"/preview.png", f"{R}豆知識素材/{folder(k)}/preview.png")):
                if os.path.exists(a):
                    u = rc("copyto", a, b)
                    if u.returncode and a.endswith(".mp4"): raise RuntimeError("Googleドライブに置けない: "+u.stderr[-200:])
            save(k, p, "ok", file=name, db=db)
        except Exception as e: bad = 1; save(k, p, "error", log=[str(e)[-500:]])
    return bad
sys.exit(main())
