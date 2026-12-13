# ショート動画: 場面ごとに N.mp4（動画）→ N.png（静止画をカメラで動かす）→ どちらも無ければキンクマの絵＋絵文字（自動）を使い、声・字幕・BGMを入れる
# 使い方: python join30.py <素材フォルダ> [--preview 秒,秒,...] [--out 出力.mp4]   設定は <素材フォルダ>/join30.json
# 場面の秒数は scenes[].secs（省略時7.5秒）。声が場面からはみ出したら書き出さずに終了コード2
import json, os, subprocess, sys, wave
import numpy as np, cv2, imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFont
from functools import lru_cache
import trivia_video as tv
W, H, FPS, SR = 1080, 1920, 30, 44100
FF = imageio_ffmpeg.get_ffmpeg_exe()
D = sys.argv[1]; C = json.load(open(os.path.join(D, "join30.json"), encoding="utf-8"))
tv.RATE = C.get("rate", 1.12)
if C.get("lang") == "en": tv.VOICE = "en-US-Chirp3-HD-Kore"   # 英語版の声
NS = len(C["scenes"]); SECS = [float(s.get("secs", 7.5)) for s in C["scenes"]]; ST = [sum(SECS[:i]) for i in range(NS+1)]; TOTAL = ST[-1]; LAST = float(C.get("credit_secs", 4.5))
clamp = lambda x: max(0.0, min(1.0, x)); ease = lambda x: (lambda u: u*u*(3-2*u))(clamp(x))
imread = lambda p: cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_COLOR)[:, :, ::-1]

# ---- 声（文ごとに作り、字幕の時刻をそこから決める）
tl, caps, OVER = [], [], False
for i, sc in enumerate(C["scenes"]):
    t = ST[i] + 0.12; room = SECS[i]-0.1-0.12-sc.get("gap", 0.3)*(len(sc["say"])-1)
    for take in range(5):   # はみ出したら声だけ作り直し、収まるものを使う
        vs = [tv.tts(s["voice"], take) for s in sc["say"]]
        if sum(v[1] for v in vs) <= room: break
    for s, (pcm, dur) in zip(sc["say"], vs):
        tl.append(dict(kind="x", start=t, vstart=t, vdur=dur, pcm=pcm, dur=dur))
        wt = [len(c.replace("*", "")) for c in s["caps"]]; u = t
        for c, w in zip(s["caps"], wt):
            d = dur*w/sum(wt); caps.append([u, u+d, c]); u += d
        t += dur + sc.get("gap", 0.3)
    end = t - sc.get("gap", 0.3); bad = end > ST[i+1]-0.1; OVER |= bad
    print(f"場面{i+1}: 声の終わり {end-ST[i]:.2f}s / {SECS[i]}s", "★はみ出し（文を短くするか secs を増やす）" if bad else "")
for a, b in zip(caps, caps[1:]): a[1] = b[0] if b[0]-a[1] < 0.6 else a[1]+0.3
caps[0][0] = 0.0; caps[-1][1] = TOTAL
for s in tl: print(f"  声 {s['start']:.2f}〜{s['start']+s['dur']:.2f}s")
if OVER: sys.exit(2)

# ---- 素材
src = []
for i in range(NS):
    v = os.path.join(D, f"{i+1}.mp4")
    if os.path.exists(v):
        raw = subprocess.run([FF, "-loglevel", "error", "-i", v, "-t", str(SECS[i]), "-vf", f"fps={FPS},scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}",
                              "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
        fr = np.frombuffer(raw, np.uint8).reshape(-1, H, W, 3); src.append(("v", fr)); print(f"場面{i+1}: 動画 {len(fr)/FPS:.2f}s")
    else:
        g = next((g for e in ("png", "jpg", "jpeg", "webp") if os.path.exists(g := os.path.join(D, f"{i+1}.{e}"))), None)
        src.append(("i", imread(g)) if g else ("a", None)); print(f"場面{i+1}:", "静止画" if g else "自動の絵")
XX, YY = np.meshgrid(np.arange(W, dtype=np.float32), np.arange(H, dtype=np.float32))
rng = np.random.default_rng(3); P = rng.random((90, 5))

def still(i, lt):
    sc, im = C["scenes"][i], src[i][1]; h, w = im.shape[:2]
    for a, b, v0, v1 in sc.get("shots") or [[0, SECS[i], [w/2, h*0.45, 1.25], [w/2, h*0.5, 1.02]]]:
        if a <= lt < b or b >= SECS[i]: break
    k = ease((lt-a)/(b-a)); cx, cy, z = [p+(q-p)*k for p, q in zip(v0, v1)]
    s = w/z/W; cx = min(max(cx, w/z/2), w-w/z/2); cy = min(max(cy, H*s/2), h-H*s/2)
    mx, my = (XX-W/2)*s+cx, (YY-H/2)*s+cy
    for m in sc.get("moves", []):          # 部分的な動き（首振り・呼吸・ふくらみ）
        x0, y0, sx, sy = m["at"]; g = np.exp(-((mx-x0)/sx)**2-((my-y0)/sy)**2)
        e = clamp((lt-m["t"][0])/0.3)*clamp((m["t"][1]-lt)/0.3)
        o = np.sin(2*np.pi*m.get("hz", 1)*(lt-m["t"][0]))
        if m["type"] == "shake": mx, my = mx-m["amp"]*o*e*g, my
        elif m["type"] == "tilt": a_ = np.radians(m["amp"])*ease((lt-m["t"][0])/1.0)*clamp((m["t"][1]-lt)/0.5)*g; mx, my = mx+(my-y0)*a_, my-(mx-x0)*a_
        elif m["type"] == "puff": q = m["amp"]*ease((lt-m["t"][0])/(m["t"][1]-m["t"][0]))*g; mx, my = mx-(mx-x0)*q, my-(my-y0)*q
        elif m["type"] == "breath": my = my-(my-y0)*m["amp"]*o*g
    out = cv2.remap(im, mx.astype(np.float32), my.astype(np.float32), cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT)
    if sc.get("mist"):                      # 油の霧・粉の舞い
        lay = np.zeros((H//2, W//2), np.float32)
        for x, y, r, sp, ph in P:
            px = ((x+0.04*np.sin(lt*1.3+ph*6)) % 1)*W/2; py = ((y+lt*(0.03+0.06*sp)) % 1)*H/2
            cv2.circle(lay, (int(px*8), int(py*8)), int((1+3.2*r)*8), float(0.25+0.55*abs(np.sin(lt*2+ph*9))), -1, cv2.LINE_AA, 3)
        lay = cv2.resize(cv2.GaussianBlur(lay, (0, 0), 1.6), (W, H))*sc["mist"]
        out = np.clip(out+lay[:, :, None]*np.array([255, 225, 170], np.float32), 0, 255).astype(np.uint8)
    return out

# ---- 自動の絵（キンクマの切り抜き＋絵文字＋明るい背景）
import math, visuals
CUT = os.environ.get("KINKUMA_CUT", "C:/VideoGen/gif/hamster/cut"); EMOJI_FONT = os.environ.get("TRIVIA_EMOJI_FONT")   # クラウドでは環境変数で渡す
PAL = [((255, 236, 179), (255, 183, 77)), ((200, 236, 255), (92, 180, 240)), ((214, 245, 214), (110, 200, 140)), ((255, 221, 226), (245, 140, 160)), ((232, 222, 255), (165, 140, 235)), ((255, 228, 205), (245, 150, 95)), ((210, 244, 240), (80, 190, 185))]
@lru_cache(None)
def pose(name, hmax=700): im = Image.open(f"{CUT}/{name}.png").convert("RGBA"); im = im.crop(im.getbbox()); k = min(820/im.width, hmax/im.height); return im.resize((int(im.width*k), int(im.height*k)), Image.LANCZOS)
@lru_cache(None)
def emo(ch, size):   # Windows標準の絵文字（Drive上の NotoColorEmoji.ttf は無くなっていたので使わない）
    ch = ch.replace("\ufe0f", "")   # 付いたままだと幅が倍に数えられ、左端が切れる（☀️❄️）
    fs = 109 if EMOJI_FONT else size   # Noto（クラウド）は109px固定なので、描いてから拡大する
    e = Image.new("RGBA", (fs*2, fs*2)); ImageDraw.Draw(e).text((fs, fs), ch, font=ImageFont.truetype(EMOJI_FONT or "C:/Windows/Fonts/seguiemj.ttf", fs), embedded_color=True, anchor="mm"); e = e.crop(e.getbbox()); return e.resize((size, int(size*e.height/e.width)), Image.LANCZOS)
@lru_cache(None)
def big(txt):
    size = 170
    while tv.JPB(size).getlength(txt) > 900: size -= 6
    f = tv.JPB(size); im = Image.new("RGBA", (W, int(size*1.6))); ImageDraw.Draw(im).text((W/2, size*0.8), txt, font=f, anchor="mm", fill=(200, 40, 40), stroke_width=int(size*0.1), stroke_fill=(255, 255, 255)); return im
def auto(i, lt):
    if i == 0: lt += 0.8   # 1コマ目から絵が出そろった状態にする（一覧の表紙にもなる）
    sc = C["scenes"][i]; c0, c1 = PAL[(C.get("theme", 0)+i) % len(PAL)]; a = np.arctan2(YY-1130, XX-540); rr = np.hypot(XX-540, YY-1130)/1300
    ray = (np.sin(a*14+lt*0.5) > 0)*0.14; k = np.clip(rr*0.75+ray, 0, 1)[..., None]
    img = Image.fromarray((np.array(c0, np.float32)*(1-k)+np.array(c1, np.float32)*k).astype(np.uint8)).convert("RGBA")
    if sc.get("big"): p = clamp(lt/0.35); tv.put(img, big(sc["big"]), W/2, 600, p, 0.6+0.4*tv.eback(p))
    es = visuals.split_emoji(sc.get("emoji", "")); top = (700 if any("/" in c for y in sc["say"] for c in y["caps"]) else 640) if not sc.get("big") else 820; sz = {1: 330, 2: 270, 3: 230}.get(len(es), 0) if not sc.get("big") else 165
    for n, ch in enumerate(es):
        p = clamp((lt-0.15-0.22*n)/0.35)
        if p > 0: tv.put(img, emo(ch, sz), W/2+(n-(len(es)-1)/2)*(sz*1.18), top+14*math.sin(lt*2.6+n), 1, max(0.05, tv.eback(p)))
    ps = sc["pose"]; m = sc.get("motion", "bounce"); q = clamp(lt/0.3); y = 1640+(1-ease(q))*500; x = W/2; sx = sy = 1.0; rot = 0
    if m == "bounce": b = abs(math.sin(lt*math.pi*1.6)); y -= 34*b; sy = 1-0.035*(1-b); sx = 1+0.03*(1-b)
    elif m == "nod": rot = 4*math.sin(lt*math.pi*2)
    elif m == "shake": x += 16*math.sin(lt*math.pi*7)*(1 if lt % 1.6 < 0.7 else 0)
    elif m == "jump": b = abs(math.sin(lt*math.pi*1.1)); y -= 110*b
    else: sy = 1+0.015*math.sin(lt*4)
    sp = pose(ps, 660 if sc.get("big") else 700); sp = sp.resize((int(sp.width*sx), int(sp.height*sy)), Image.BILINEAR)
    if rot: h0 = sp.height; sp = sp.rotate(rot, Image.BICUBIC, expand=True); y += (sp.height-h0)/2
    sh = Image.new("RGBA", (560, 70)); ImageDraw.Draw(sh).ellipse((0, 0, 559, 69), fill=(60, 40, 20, 60)); tv.put(img, sh, W/2, 1632, ease(q))
    tv.paste(img, sp, int(x-sp.width/2), int(y-sp.height)); return np.asarray(img.convert("RGB"))

def shot(i, lt):
    if src[i][0] == "v": fr = src[i][1]; return fr[min(len(fr)-1, int(lt*FPS))]
    return still(i, lt) if src[i][0] == "i" else auto(i, lt)

@lru_cache(None)
def cap_img(txt, size):
    f = tv.JPB(size); lines = []
    for ln in txt.split("/"):
        runs = [(r, j % 2 == 1) for j, r in enumerate(ln.split("*")) if r]; lines.append((runs, sum(f.getlength(r) for r, _ in runs)))
    lh = int(size*1.34); im = Image.new("RGBA", (W, lh*len(lines)+40)); d = ImageDraw.Draw(im)
    if EMOJI_FONT and max(x for _, x in lines) > 980 and size > 80: return cap_img(txt, size-4)   # クラウドはフォントの幅が少し違うため
    assert max(x for _, x in lines) <= 980, ("字幕が長い", txt)
    for pas in (0, 1):
        for n, (runs, wd) in enumerate(lines):
            x = (W-wd)/2
            for r, hot in runs:
                d.text((x, 16+n*lh), r, font=f, fill=(255, 214, 64) if hot else (255, 255, 255), **(dict(stroke_width=int(size*0.13), stroke_fill=(20, 14, 10)) if pas == 0 else {}))
                x += f.getlength(r)
    return im

def frame(n):
    t = n/FPS; i = max(k for k in range(NS) if t >= ST[k]-1e-6); lt = max(0.0, t-ST[i]); a = shot(i, lt)
    if i and lt < 0.2: a = (a*(lt/0.2)+shot(i-1, SECS[i-1]-1/FPS)*(1-lt/0.2)).astype(np.uint8)
    img = Image.fromarray(a).convert("RGBA")
    for m in C["scenes"][i].get("marks", []) if src[i][0] == "i" else []:   # ×印
        if m["t"][0] <= lt < m["t"][1]:
            lay = Image.new("RGBA", (W, H)); d = ImageDraw.Draw(lay); x, y, r = m["at"]; r *= 1+0.5*(1-ease((lt-m["t"][0])/0.18))
            for col, wd in (((255, 255, 255, 255), 58), ((230, 40, 40, 255), 38)):
                for q in (1, -1):
                    d.line((x-r, y-q*r, x+r, y+q*r), fill=col, width=wd)
                    for e in (1, -1): d.ellipse((x+e*r-wd/2, y+e*q*r-wd/2, x+e*r+wd/2, y+e*q*r+wd/2), fill=col)
            img.alpha_composite(lay)
    tv.put(img, tv.chip(C["label"], (255, 255, 255, 255), (20, 14, 10, 170), 36), W/2, 170)
    for c0, c1, txt in caps:
        if c0 <= t < c1: tv.put(img, cap_img(txt, C.get("cap_size", 88 if src[i][0] != "a" else 96)), W/2, C.get("cap_y", 1440) if src[i][0] != "a" else 368, 1 if c0 == 0 else clamp((t-c0)/0.08+0.3), 1 if c0 == 0 else 0.9+0.1*tv.eback(clamp((t-c0)/0.2)))
    if t > TOTAL-LAST: tv.put(img, tv.chip(C["credit"], (255, 255, 255, 255), (20, 14, 10, 170), 30), W/2, C.get("cap_y", 1440)+(220 if "cap_y" not in C else 150) if src[i][0] != "a" else 1710, clamp((t-TOTAL+LAST)/0.4))
    return np.asarray(img.convert("RGB"))

if "--preview" in sys.argv:
    ts = [float(x) for x in sys.argv[sys.argv.index("--preview")+1].split(",")]
    ims = [Image.fromarray(frame(int(x*FPS))).resize((360, 640)) for x in ts]; cols = 5; sheet = Image.new("RGB", (360*cols, 640*((len(ims)+cols-1)//cols)))
    for k, m in enumerate(ims): sheet.paste(m, (k % cols*360, k//cols*640))
    sheet.save(os.path.join(D, "preview.png")); sys.exit()

# ---- 音
wav = os.path.join(tv.HERE, "_join30.wav"); tv.audio(tl, TOTAL, wav)
with wave.open(wav) as w: mix = np.frombuffer(w.readframes(w.getnframes()), np.int16).reshape(-1, 2)/32768.0
mix = mix.copy()
for i in range(NS):
    if src[i][0] == "v":
        r = subprocess.run([FF, "-loglevel", "error", "-i", os.path.join(D, f"{i+1}.mp4"), "-t", str(SECS[i]), "-vn", "-f", "s16le", "-ac", "2", "-ar", str(SR), "-"], capture_output=True).stdout
        x = np.frombuffer(r, np.int16).reshape(-1, 2)/32768.0*0.35; s = int(ST[i]*SR); e = min(len(mix), s+len(x)); mix[s:e] += x[:e-s]
    else:
        for a, b, amp in (C["scenes"][i].get("hiss", []) if src[i][0] == "i" else []):   # 油・霧の音
            s, e = int((ST[i]+a)*SR), int((ST[i]+b)*SR); y = np.arange(e-s)/(e-s); z = np.random.default_rng(5).standard_normal(e-s); z = np.diff(z, prepend=0)
            mix[s:e] += (z*np.sin(np.pi*y)**0.6*amp)[:, None]
mix *= 0.89/np.abs(mix).max()
with wave.open(wav, "wb") as w: w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR); w.writeframes((mix*32767).astype(np.int16).tobytes())
out = sys.argv[sys.argv.index("--out")+1] if "--out" in sys.argv else os.path.join(D, C["out"]); N = round(TOTAL*FPS)
if os.path.exists(out):
    import shutil, datetime; b = out[:-4]+"_bak_"+datetime.datetime.now().strftime("%Y%m%d_%H%M%S")+".mp4"; shutil.copy2(out, b); print("退避", b)
tmp = os.path.join(tv.HERE, "_join30.mp4")
p = subprocess.Popen([FF, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-i", wav, "-c:v", "libx264", "-preset", "medium", "-crf", "19",
                      "-maxrate", "12M", "-bufsize", "24M", "-pix_fmt", "yuv420p", "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-ar", "44100", "-c:a", "aac", "-b:a", "192k", "-t", str(TOTAL), "-movflags", "+faststart", tmp], stdin=subprocess.PIPE)
for n in range(N): p.stdin.write(frame(n).tobytes())
p.stdin.close(); assert p.wait() == 0
import shutil; shutil.copyfile(tmp, out); print("完成", out)
