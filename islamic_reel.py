import asyncio
import json
import math
import os
import re
import struct
import subprocess
import wave
from PIL import Image, ImageDraw, ImageFilter, ImageFont
import requests

try:
    import edge_tts
    HAS_TTS = True
except ImportError:
    HAS_TTS = False

W, H = 1080, 1920
FINAL_MP4 = os.path.abspath("final_islamic_short.mp4")
HISTORY_FILE = os.path.abspath("islamic_history.json")
PIXABAY_VIDEO_API = "https://" + "pixabay.com/api/videos/"
PIXABAY_PHOTO_API = "https://" + "pixabay.com/api/"
GEMINI_BASE_URL = "https://" + "generativelanguage.googleapis.com/v1beta/models"

FALLBACK_QUIZ = [
    {
        "question": "زندگی کی آخری ساعتوں میں\nانسان کو کیا یاد آتا ہے؟",
        "options": [("A)", "money", "دولت"), ("B)", "family", "رشتے"), ("C)", "mistake", "غلطیاں")],
        "correct_index": 2,
        "answer_label": "درست جواب: غلطیاں",
        "question_speech": "زندگی کی آخری ساعتوں میں انسان کو کیا یاد آتا ہے؟ دولت، رشتے، یا غلطیاں؟",
        "answer_speech": "درست جواب ہے: غلطیاں۔",
    },
    {
        "question": "اللہ اپنے بندے سے\nکب سب سے زیادہ خوش ہوتا ہے؟",
        "options": [("A)", "sleep", "جب وہ سوتا ہے"), ("B)", "football", "جب وہ کھیلتا ہے"), ("C)", "mosque", "جب وہ توبہ کرتا ہے")],
        "correct_index": 2,
        "answer_label": "درست جواب: جب وہ توبہ کرتا ہے",
        "question_speech": "اللہ اپنے بندے سے کب سب سے زیادہ خوش ہوتا ہے؟ جب وہ سوتا ہے، کھیلتا ہے، یا توبہ کرتا ہے؟",
        "answer_speech": "درست جواب ہے: جب وہ توبہ کرتا ہے۔",
    },
]


def clean_str(raw: str) -> str:
    return "".join(ch for ch in (raw or "") if ord(ch) < 128 and not ch.isspace())


def discover_urdu_font() -> str:
    for p in [
        "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansArabic-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]:
        if os.path.exists(p):
            return p
    return "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


URDU_FONT_FILE = discover_urdu_font()


def get_latin_font(size: int) -> ImageFont.FreeTypeFont:
    for p in ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf"]:
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def esc_dt(s: str) -> str:
    for a, b in [("\\", "\\\\"), (":", "\\:"), ("'", "\\'"), ("%", "\\%"), ("[", "\\["), ("]", "\\]")]:
        s = s.replace(a, b)
    return s


def run_cmd(cmd: list[str]):
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        print("CMD FAILED:", " ".join(cmd))
        print("STDERR:", res.stderr[-1200:])
        raise RuntimeError(f"Exit {res.returncode}")


def load_history() -> list[str]:
    if not os.path.exists(HISTORY_FILE):
        return []
    try:
        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
            return d if isinstance(d, list) else []
    except Exception:
        return []


def save_history(used: list[str]) -> None:
    hist = load_history()
    for q in used:
        c = " ".join(q.split())
        if c and c not in hist:
            hist.append(c)
    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(hist[-200:], f, ensure_ascii=False, indent=2)


def generate_gemini_quiz() -> list[dict]:
    key = clean_str(os.environ.get("GEMINI_API_KEY", ""))
    if not key:
        return FALLBACK_QUIZ
    avoid = "\n".join(f"- {q}" for q in load_history()[-30:])
    prompt = (
        "Generate 2 short Islamic quiz questions in Urdu for a YouTube Short.\n"
        "Max 2 short lines per question, 1-3 Urdu words per option, 1-2 simple English words per option (e.g. money, family, mosque, quran, sleep).\n"
        f"Avoid:\n{avoid}\n"
        'Return ONLY JSON list of 2 items: [{"question":"سطر 1\\nسطر 2","options":[["A)","word1","آپشن 1"],["B)","word2","آپشن 2"],["C)","word3","آپشن 3"]],"correct_index":1,"answer_label":"درست جواب: آپشن 2","question_speech":"سوال؟","answer_speech":"جواب۔"}]'
    )
    for m in ["gemini-2.5-flash", "gemini-2.0-flash"]:
        try:
            endpoint = f"{GEMINI_BASE_URL}/{m}:generateContent"
            r = requests.post(
                endpoint,
                params={"key": key},
                json={"contents": [{"parts": [{"text": prompt}]}]},
                timeout=25,
            )
            r.raise_for_status()
            txt = r.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
            if txt.startswith("```"):
                txt = re.sub(r"^```(?:json)?\s*|\s*```$", "", txt, flags=re.S).strip()
            data = json.loads(txt)
            if isinstance(data, list) and len(data) >= 2:
                out = []
                for it in data[:2]:
                    opts = [(str(o[0]), str(o[1]), str(o[2])) for o in it.get("options", [])[:3]]
                    if len(opts) == 3 and it.get("question"):
                        qt = str(it["question"])
                        al = str(it.get("answer_label", ""))
                        out.append({
                            "question": qt,
                            "options": opts,
                            "correct_index": int(it.get("correct_index", 0)) % 3,
                            "answer_label": al,
                            "question_speech": str(it.get("question_speech", qt)),
                            "answer_speech": str(it.get("answer_speech", al)),
                        })
                if len(out) == 2:
                    return out
        except Exception as e:
            print(f"Gemini err ({m}):", repr(e))
    return FALLBACK_QUIZ


def _dl_video(url: str, out_p: str) -> bool:
    u = clean_str(url)
    if not u.startswith(("http://", "https://")):
        return False
    r = requests.get(u, timeout=20, allow_redirects=True)
    r.raise_for_status()
    if len(r.content) < 10000:
        return False
    with open(out_p, "wb") as f:
        f.write(r.content)
    p = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0", out_p], capture_output=True, text=True)
    return p.returncode == 0 and "video" in p.stdout


def _dl_img(url: str, out_p: str) -> bool:
    u = clean_str(url)
    if not u.startswith(("http://", "https://")):
        return False
    headers = {"User-Agent": "IslamicQuizBot/1.0 Mozilla/5.0"}
    r = requests.get(u, headers=headers, timeout=14, allow_redirects=True)
    r.raise_for_status()
    if len(r.content) < 2500:
        return False
    with open(out_p, "wb") as f:
        f.write(r.content)
    with Image.open(out_p) as im:
        im.verify()
    with Image.open(out_p) as im:
        im.convert("RGB").save(out_p, "JPEG", quality=90)
    return True


def _photo_to_frames(photo_jpg: str, pat: str, work_dir: str, tag: str, w: int, h: int, dur: float) -> str:
    im = Image.open(photo_jpg).convert("RGB")
    n_frames = int(dur * 30)
    for f_i in range(n_frames):
        zoom = 1.0 + 0.08 * math.sin((f_i / max(1, n_frames - 1)) * math.pi)
        sw, sh = int(w * zoom), int(h * zoom)
        sc = max(sw / im.width, sh / im.height)
        rw, rh = max(1, int(im.width * sc)), max(1, int(im.height * sc))
        sub = (
            im.resize((rw, rh), Image.Resampling.LANCZOS)
            .crop(((rw - sw) // 2, (rh - sh) // 2, (rw + sw) // 2, (rh + sh) // 2))
            .resize((w, h), Image.Resampling.LANCZOS)
        )
        sub.save(os.path.join(work_dir, f"{tag}_frames_{f_i+1:04d}.png"))
    return pat


def prepare_option_clip(query: str, work_dir: str, tag: str, w: int = 204, h: int = 160, dur: float = 4.0) -> str | None:
    key = clean_str(os.environ.get("PIXABAY_API_KEY", ""))
    words = [x for x in re.sub(r"[^A-Za-z\s]+", " ", query or "").split() if len(x) >= 2]
    sq = " ".join(words[:2])
    print(f"Media[{tag}] q='{sq}' key_len={len(key)}")
    if not sq or not key:
        return None
    raw_mp4 = os.path.join(work_dir, f"{tag}_raw.mp4")
    pat = os.path.join(work_dir, f"{tag}_frames_%04d.png")
    try:
        r = requests.get(
            PIXABAY_VIDEO_API,
            params={"key": key, "q": sq, "safesearch": "true", "per_page": 5},
            timeout=12,
        )
        r.raise_for_status()
        hits = r.json().get("hits", [])
        print(f"  Pixabay video hits={len(hits)} for '{sq}'")
        for hit in hits:
            vids = hit.get("videos", {})
            cand = (vids.get("tiny") or {}).get("url") or (vids.get("small") or {}).get("url") or (vids.get("medium") or {}).get("url")
            if cand and _dl_video(cand, raw_mp4):
                vf = f"trim=duration={dur:.2f},setpts=PTS-STARTPTS,scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},fps=30,format=rgba"
                run_cmd(["ffmpeg", "-y", "-i", raw_mp4, "-t", f"{dur:.2f}", "-vf", vf, "-an", "-c:v", "png", pat])
                print(f"  OK_VIDEO for '{sq}'")
                return pat
    except Exception as e:
        print("  Pixabay video err:", sq, repr(e))

    photo_jpg = os.path.join(work_dir, f"{tag}_photo.jpg")
    try:
        r = requests.get(
            PIXABAY_PHOTO_API,
            params={"key": key, "q": sq, "image_type": "photo", "safesearch": "true", "per_page": 6},
            timeout=10,
        )
        r.raise_for_status()
        for hit in r.json().get("hits", []):
            img_url = hit.get("webformatURL") or hit.get("largeImageURL")
            if img_url and _dl_img(img_url, photo_jpg):
                print(f"  OK_PHOTO for '{sq}'")
                return _photo_to_frames(photo_jpg, pat, work_dir, tag, w, h, dur)
    except Exception as e:
        print("  Pixabay photo err:", sq, repr(e))
    return None


def make_bg() -> Image.Image:
    base = Image.new("RGB", (W, H), (10, 42, 36))
    draw = ImageDraw.Draw(base)
    for y in range(H):
        t = y / H
        draw.line([(0, y), (W, y)], fill=(int(10 + 8 * t), int(46 + 34 * math.sin(t * math.pi) - 10 * t), int(38 + 26 * t)))
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse([120, 120, 960, 620], fill=(212, 175, 55, 42))
    gd.ellipse([60, 760, 1020, 1620], fill=(28, 128, 96, 55))
    return Image.alpha_composite(base.convert("RGBA"), glow.filter(ImageFilter.GaussianBlur(95))).convert("RGB")


def draw_card(canvas: Image.Image, box: list[int], rad: int, fill, outline, width: int = 3):
    lay = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(lay).rounded_rectangle(box, radius=rad, fill=fill, outline=outline, width=width)
    canvas.alpha_composite(lay)


def render_base(item: dict, out_png: str, timer_num: int | None = None, show_ans: bool = False) -> str:
    bg = make_bg().convert("RGBA")
    t_font = get_latin_font(54)
    draw_card(bg, [330, 106, 750, 164], 29, (20, 62, 52, 238), (218, 178, 76, 220), 2)
    draw_card(bg, [58, 192, 1022, 588], 34, (252, 250, 244, 252), (214, 176, 82, 210), 3)
    if timer_num is not None and not show_ans:
        draw_card(bg, [84, 616, 996, 650], 17, (18, 56, 48, 230), (214, 176, 82, 140), 2)
        fw = max(24, int(902 * max(0.06, min(1.0, timer_num / 5.0))))
        ImageDraw.Draw(bg).rounded_rectangle([89, 621, 89 + fw, 645], radius=12, fill=(226, 182, 72, 255))
    sy, rh, gp = 678, 192, 22
    c_idx = item.get("correct_index", 0)
    for i in range(3):
        y1 = sy + i * (rh + gp)
        win = show_ans and i == c_idx
        draw_card(bg, [58, y1, 1022, y1 + rh], 28, (255, 247, 204, 255) if win else (252, 250, 244, 248), (46, 175, 102, 255) if win else (214, 176, 82, 165), 4 if win else 3)
    if timer_num is not None and not show_ans:
        draw_card(bg, [445, 1326, 635, 1426], 28, (16, 52, 44, 245), (226, 182, 72, 235), 3)
        ImageDraw.Draw(bg).text((540, 1376), str(timer_num), fill=(248, 212, 92, 255), font=t_font, anchor="mm")
    if show_ans and item.get("answer_label"):
        draw_card(bg, [58, 1326, 1022, 1426], 28, (20, 118, 72, 250), (232, 194, 88, 240), 3)
    bg.convert("RGB").save(out_png)
    return out_png


def build_mask(w: int, h: int, rad: int, out_png: str) -> str:
    m = Image.new("L", (w, h), 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, w, h], radius=rad, fill=255)
    m.save(out_png)
    return out_png


def render_slot(base_png: str, item: dict, clips: list[str | None], mask_png: str, dur: float, out_mp4: str, work_dir: str, tag: str, show_ans: bool = False):
    tw, th, sy, rh, gp = 204, 160, 678, 192, 22
    c_idx = item.get("correct_index", 0)
    inputs = ["-loop", "1", "-framerate", "30", "-i", base_png]
    fparts = ["[0:v]format=rgba[bg0]"]
    cur, ni = "bg0", 1
    for i in range(3):
        if clips[i]:
            tx, ty = 78, sy + i * (rh + gp) + 16
            inputs += ["-framerate", "30", "-i", clips[i], "-loop", "1", "-framerate", "30", "-i", mask_png]
            fparts += [
                f"[{ni}:v]scale={tw}:{th},format=rgba[vc{i}]",
                f"[{ni+1}:v]scale={tw}:{th},format=gray[mk{i}]",
                f"[vc{i}][mk{i}]alphamerge[optc{i}]",
                f"[{cur}][optc{i}]overlay={tx}:{ty}:eof_action=repeat[bg_opt{i}]",
            ]
            cur, ni = f"bg_opt{i}", ni + 2
    b_font = get_latin_font(34)
    for i in range(3):
        tx, ty = 78, sy + i * (rh + gp) + 16
        win = show_ans and i == c_idx
        bi = Image.new("RGBA", (46, 42), (0, 0, 0, 0))
        bd = ImageDraw.Draw(bi)
        bd.rounded_rectangle([0, 0, 46, 42], radius=11, fill=(22, 122, 74, 255) if win else (18, 54, 46, 245), outline=(226, 182, 72, 220), width=2)
        bd.text((23, 21), ["A", "B", "C"][i], fill=(255, 248, 220, 255), font=b_font, anchor="mm")
        bp = os.path.join(work_dir, f"{tag}_b_{i}.png")
        bi.save(bp)
        inputs += ["-loop", "1", "-framerate", "30", "-i", bp]
        fparts.append(f"[{cur}][{ni}:v]overlay={tx+10}:{ty+10}:eof_action=pass[bg_b{i}]")
        cur, ni = f"bg_b{i}", ni + 1
    fa = esc_dt(URDU_FONT_FILE)
    tsteps = [f"[{cur}]format=yuv420p[v0]"]
    tc = "v0"
    tsteps.append(f"[{tc}]drawtext=fontfile='{fa}':text='{esc_dt('مدینہ کوئز')}':fontcolor=#F5DF98:fontsize=34:x=(w-text_w)/2:y=135-text_h/2[vt]")
    tc = "vt"
    qlines = [x.strip() for x in item["question"].split("\n") if x.strip()]
    qpos = [(qlines[0], 390)] if len(qlines) == 1 else [(qlines[0], 338), (qlines[1], 442)]
    for qi, (ql, yp) in enumerate(qpos):
        tsteps.append(f"[{tc}]drawtext=fontfile='{fa}':text='{esc_dt(ql)}':fontcolor=#132420:fontsize=68:x=(w-text_w)/2:y={yp}-text_h/2[vq{qi}]")
        tc = f"vq{qi}"
    for i, (_, _, lbl) in enumerate(item["options"][:3]):
        yc = sy + i * (rh + gp) + rh // 2
        tsteps.append(f"[{tc}]drawtext=fontfile='{fa}':text='{esc_dt(lbl.strip())}':fontcolor=#132420:fontsize=56:x=984-text_w:y={yc}-text_h/2[vo{i}]")
        tc = f"vo{i}"
    if show_ans and item.get("answer_label"):
        tsteps.append(f"[{tc}]drawtext=fontfile='{fa}':text='{esc_dt(item['answer_label'].strip())}':fontcolor=#FFFDF5:fontsize=46:x=(w-text_w)/2:y=1376-text_h/2[vout]")
        tc = "vout"
    run_cmd(["ffmpeg", "-y"] + inputs + ["-filter_complex", ";".join(fparts + tsteps), "-map", f"[{tc}]", "-t", f"{dur:.3f}", "-c:v", "libx264", "-preset", "fast", "-crf", "21", out_mp4])


async def _tts(text: str, out_mp3: str):
    for v in ["ur-PK-AsadNeural", "ur-PK-UzmaNeural"]:
        try:
            await asyncio.wait_for(edge_tts.Communicate(text, voice=v, rate="+0%", pitch="-2Hz").save(out_mp3), timeout=20)
            if os.path.exists(out_mp3) and os.path.getsize(out_mp3) > 400:
                return
        except Exception as e:
            print("TTS retry:", v, e)


def _mp3_samples(mp3_p: str, sr: int, work_dir: str, tag: str) -> list[float]:
    if not (HAS_TTS and os.path.exists(mp3_p) and os.path.getsize(mp3_p) > 400):
        return []
    wt = os.path.join(work_dir, f"{tag}_tmp.wav")
    try:
        run_cmd(["ffmpeg", "-y", "-i", mp3_p, "-ar", str(sr), "-ac", "1", "-f", "wav", wt])
        with wave.open(wt, "rb") as wf:
            n = wf.getnframes()
            raw = struct.unpack(f"<{n}h", wf.readframes(n))
            return [(x / 32768.0) * 0.96 for x in raw]
    except Exception as e:
        print("WAV err:", tag, e)
        return []


def build_track(item: dict, out_wav: str, work_dir: str) -> tuple[str, float, float, float]:
    sr = 44100
    b = os.path.basename(out_wav)
    qs, asamp = [], []
    qt = item.get("question_speech", "").strip()
    if HAS_TTS and qt:
        qm = os.path.join(work_dir, f"{b}_q.mp3")
        asyncio.run(_tts(qt, qm))
        qs = _mp3_samples(qm, sr, work_dir, f"{b}_q")
    intro = max(3.0, len(qs) / sr + 0.25)
    at = item.get("answer_speech", item.get("answer_label", "")).strip()
    if HAS_TTS and at:
        am = os.path.join(work_dir, f"{b}_a.mp3")
        asyncio.run(_tts(at, am))
        asamp = _mp3_samples(am, sr, work_dir, f"{b}_a")
    buzz, timer = 0.8, 5.0
    ans = max(2.2, buzz + len(asamp) / sr + 0.35)
    tot = intro + timer + ans
    smp = [0.0] * int(tot * sr)
    for i, val in enumerate(qs):
        if i < len(smp):
            smp[i] += val
    for s_i in range(5):
        pos0 = int((intro + s_i) * sr)
        for k in range(int(0.06 * sr)):
            if pos0 + k < len(smp):
                tr = k / sr
                env = math.exp(-k / (0.016 * sr))
                smp[pos0 + k] += 0.34 * env * math.sin(2 * math.pi * 1650 * tr) + 0.16 * env * math.sin(2 * math.pi * 680 * tr)
    bs = int((intro + timer) * sr)
    bl = int(buzz * sr)
    for k in range(bl):
        if bs + k < len(smp):
            tr = k / sr
            fd = min(1.0, k / (0.015 * sr)) * min(1.0, (bl - k) / (0.06 * sr))
            smp[bs + k] += (0.28 * math.sin(2 * math.pi * 660 * tr) + 0.11 * math.sin(2 * math.pi * 1320 * tr)) * fd
    a_s = int((intro + timer + buzz + 0.1) * sr)
    for i, val in enumerate(asamp):
        if a_s + i < len(smp):
            smp[a_s + i] += val
    with wave.open(out_wav, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        buf = bytearray()
        for s in smp:
            iv = int(max(-0.98, min(0.98, s)) * 32767)
            buf.extend(struct.pack("<hh", iv, iv))
        wf.writeframes(buf)
    return out_wav, intro, timer, ans


def main():
    wd = os.path.abspath("quiz_build")
    os.makedirs(wd, exist_ok=True)
    print("Starting islamic_reel.py ->", FINAL_MP4)
    items = generate_gemini_quiz()
    mask = build_mask(204, 160, 20, os.path.join(wd, "thumb_mask.png"))
    vparts, aparts, tot_sec = [], [], 0.0
    for qi, it in enumerate(items[:2]):
        print(f"Building Q{qi+1}...")
        clips = [prepare_option_clip(q, wd, f"q{qi+1}_o{oi+1}") for oi, (_, q, _) in enumerate(it["options"][:3])]
        wp = os.path.join(wd, f"q{qi+1}_full.wav")
        _, intro, timer, ans = build_track(it, wp, wd)
        aparts.append(wp)
        tot_sec += intro + timer + ans
        slots = [("q_intro", intro, None, False), ("t_5", 1.0, 5, False), ("t_4", 1.0, 4, False), ("t_3", 1.0, 3, False), ("t_2", 1.0, 2, False), ("t_1", 1.0, 1, False), ("t_ans", ans, None, True)]
        for tg, dur, tn, ia in slots:
            bp = os.path.join(wd, f"q{qi+1}_{tg}_base.png")
            mp = os.path.join(wd, f"q{qi+1}_{tg}.mp4")
            render_base(it, bp, timer_num=tn, show_ans=ia)
            render_slot(bp, it, clips, mask, dur, mp, wd, f"q{qi+1}_{tg}", show_ans=ia)
            vparts.append(mp)
    vl = os.path.join(wd, "v_list.txt")
    al = os.path.join(wd, "a_list.txt")
    with open(vl, "w", encoding="utf-8") as f:
        f.writelines(f"file '{x}'\n" for x in vparts)
    with open(al, "w", encoding="utf-8") as f:
        f.writelines(f"file '{x}'\n" for x in aparts)
    mv = os.path.join(wd, "merged_v.mp4")
    ma = os.path.join(wd, "merged_a.wav")
    run_cmd(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", vl, "-c", "copy", mv])
    run_cmd(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", al, "-c", "copy", ma])
    fd = min(59.0, tot_sec)
    run_cmd(["ffmpeg", "-y", "-i", mv, "-i", ma, "-t", f"{fd:.2f}", "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "128k", FINAL_MP4])
    save_history([x["question"] for x in items[:2]])
    print(f"Successfully built {FINAL_MP4} ({fd:.1f}s, {os.path.getsize(FINAL_MP4)} bytes)")


if __name__ == "__main__":
    main()
