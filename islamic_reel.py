import asyncio
import json
import math
import os
import re
import struct
import subprocess
from urllib.parse import quote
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

FALLBACK_QUIZ = [
    {
        "question": "زندگی کی آخری ساعتوں میں\nانسان کو کیا یاد آتا ہے؟",
        "options": [
            ("A)", "money", "دولت"),
            ("B)", "family", "رشتے"),
            ("C)", "mistake", "غلطیاں"),
        ],
        "correct_index": 2,
        "answer_label": "درست جواب: غلطیاں",
        "question_speech": (
            "زندگی کی آخری ساعتوں میں انسان کو کیا یاد آتا ہے؟"
            " دولت، رشتے، یا غلطیاں؟"
        ),
        "answer_speech": "درست جواب ہے: غلطیاں۔",
    },
    {
        "question": "اللہ اپنے بندے سے\nکب سب سے زیادہ خوش ہوتا ہے؟",
        "options": [
            ("A)", "sleep", "جب وہ سوتا ہے"),
            ("B)", "football", "جب وہ کھیلتا ہے"),
            ("C)", "mosque", "جب وہ توبہ کرتا ہے"),
        ],
        "correct_index": 2,
        "answer_label": "درست جواب: جب وہ توبہ کرتا ہے",
        "question_speech": (
            "اللہ اپنے بندے سے کب سب سے زیادہ خوش ہوتا ہے؟"
            " جب وہ سوتا ہے، کھیلتا ہے، یا توبہ کرتا ہے؟"
        ),
        "answer_speech": "درست جواب ہے: جب وہ توبہ کرتا ہے۔",
    },
]


def clean_str(raw: str) -> str:
    return "".join(
        ch for ch in (raw or "") if ord(ch) < 128 and not ch.isspace()
    )


def discover_urdu_font() -> str:
    paths = [
        "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansArabic-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]
    for p in paths:
        if os.path.exists(p):
            return p
    return "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


URDU_FONT_FILE = discover_urdu_font()


def get_latin_font(size: int) -> ImageFont.FreeTypeFont:
    paths = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
    ]
    for p in paths:
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def esc_dt(s: str) -> str:
    s = s.replace("\\", "\\\\")
    s = s.replace(":", "\\:")
    s = s.replace("'", "\\'")
    s = s.replace("%", "\\%")
    s = s.replace("[", "\\[")
    s = s.replace("]", "\\]")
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
            data = json.load(f)
            if isinstance(data, list):
                return data
    except Exception:
        pass
    return []


def save_history(questions_used: list[str]) -> None:
    history = load_history()
    for q in questions_used:
        clean = " ".join(q.split())
        if clean and clean not in history:
            history.append(clean)
    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(history[-200:], f, ensure_ascii=False, indent=2)


def generate_gemini_quiz() -> list[dict]:
    api_key = clean_str(os.environ.get("GEMINI_API_KEY", ""))
    if not api_key:
        return FALLBACK_QUIZ

    avoid_text = "\n".join(f"- {q}" for q in load_history()[-30:])
    prompt = (
        "Generate 2 short Islamic quiz questions in Urdu for a YouTube Short.\n"
        "Rules: max 2 short lines per question, 1-3 Urdu words per option, "
        "and 1-2 simple English search words per option "
        '(e.g. "money", "family", "mosque", "quran", "sleep").\n'
        f"Avoid:\n{avoid_text}\n"
        "Return ONLY valid JSON list of 2 items:\n"
        '[{"question":"سطر 1\\nسطر 2",'
        '"options":[["A)","word1","آپشن 1"],["B)","word2","آپشن 2"],["C)","word3","آپشن 3"]],'
        '"correct_index":1,"answer_label":"درست جواب: آپشن 2",'
        '"question_speech":"سوال اور آپشنز؟",'
        '"answer_speech":"درست جواب ہے: آپشن 2۔"}]'
    )

    for model_name in ["gemini-2.5-flash", "gemini-2.0-flash"]:
        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{model_name}:generateContent?key={api_key}"
        )
        try:
            payload = {"contents": [{"parts": [{"text": prompt}]}]}
            res = requests.post(url, json=payload, timeout=25)
            res.raise_for_status()
            body = res.json()
            parts = body["candidates"][0]["content"]["parts"]
            txt = parts[0]["text"].strip()
            if txt.startswith("```"):
                txt = re.sub(r"^```(?:json)?\s*|\s*```$", "", txt, flags=re.S)
                txt = txt.strip()
            data = json.loads(txt)
            if isinstance(data, list) and len(data) >= 2:
                out = []
                for item in data[:2]:
                    raw_opts = item.get("options", [])[:3]
                    opts = [
                        (str(o[0]), str(o[1]), str(o[2])) for o in raw_opts
                    ]
                    if len(opts) == 3 and item.get("question"):
                        q_txt = str(item["question"])
                        ans_lbl = str(item.get("answer_label", ""))
                        out.append({
                            "question": q_txt,
                            "options": opts,
                            "correct_index": int(item.get("correct_index", 0)) % 3,
                            "answer_label": ans_lbl,
                            "question_speech": str(
                                item.get("question_speech", q_txt)
                            ),
                            "answer_speech": str(
                                item.get("answer_speech", ans_lbl)
                            ),
                        })
                if len(out) == 2:
                    return out
        except Exception as e:
            print(f"Gemini error ({model_name}):", repr(e))
    return FALLBACK_QUIZ


def _download_valid_video(url: str, out_path: str) -> bool:
    clean_url = clean_str(url)
    if not clean_url.startswith(("http://", "https://")):
        return False
    r = requests.get(clean_url, timeout=20, allow_redirects=True)
    r.raise_for_status()
    if len(r.content) < 10000:
        return False
    with open(out_path, "wb") as f:
        f.write(r.content)
    probe = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "stream=codec_type",
            "-of",
            "csv=p=0",
            out_path,
        ],
        capture_output=True,
        text=True,
    )
    return probe.returncode == 0 and "video" in probe.stdout


def _download_valid_img(url: str, out_path: str) -> bool:
    clean_url = clean_str(url)
    if not clean_url.startswith(("http://", "https://")):
        return False
    headers = {
        "User-Agent": "IslamicQuizBot/1.0 ([https://example.com](https://example.com)) Mozilla/5.0"
    }
    r = requests.get(
        clean_url, headers=headers, timeout=14, allow_redirects=True
    )
    r.raise_for_status()
    if len(r.content) < 2500:
        return False
    with open(out_path, "wb") as f:
        f.write(r.content)
    with Image.open(out_path) as im:
        im.verify()
    with Image.open(out_path) as im:
        im.convert("RGB").save(out_path, "JPEG", quality=90)
    return True


def build_rounded_mask_png(w: int, h: int, radius: int, out_png: str) -> str:
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [0, 0, w, h], radius=radius, fill=255
    )
    mask.save(out_png)
    return out_png


def prepare_option_clip(
    query: str,
    work_dir: str,
    tag: str,
    w: int = 204,
    h: int = 160,
    clip_dur: float = 4.0,
) -> str | None:
    api_key = clean_str(os.environ.get("PIXABAY_API_KEY", ""))
    cleaned = re.sub(r"[^A-Za-z\s]+", " ", query or "").strip()
    words = [item for item in cleaned.split() if len(item) >= 2]
    short_q = " ".join(words[:2])
    print(f"Media[{tag}] q='{short_q}' key_len={len(api_key)}")
    if not short_q or not api_key:
        return None

    raw_mp4 = os.path.join(work_dir, f"{tag}_raw.mp4")
    frame_pat = os.path.join(work_dir, f"{tag}_frames_%04d.png")

    try:
        v_url = (
            "[https://pixabay.com/api/videos/](https://pixabay.com/api/videos/)"
            f"?key={api_key}&q={quote(short_q)}&safesearch=true&per_page=5"
        )
        r = requests.get(v_url, timeout=12)
        r.raise_for_status()
        hits = r.json().get("hits", [])
        print(f"  Pixabay video hits={len(hits)} for '{short_q}'")
        for hit in hits:
            vids = hit.get("videos", {})
            cand = (
                (vids.get("tiny") or {}).get("url")
                or (vids.get("small") or {}).get("url")
                or (vids.get("medium") or {}).get("url")
            )
            if cand and _download_valid_video(cand, raw_mp4):
                vf = (
                    f"trim=duration={clip_dur:.2f},setpts=PTS-STARTPTS,"
                    f"scale={w}:{h}:force_original_aspect_ratio=increase,"
                    f"crop={w}:{h},fps=30,format=rgba"
                )
                run_cmd([
                    "ffmpeg",
                    "-y",
                    "-i",
                    raw_mp4,
                    "-t",
                    f"{clip_dur:.2f}",
                    "-vf",
                    vf,
                    "-an",
                    "-c:v",
                    "png",
                    frame_pat,
                ])
                print(f"  OK_VIDEO for '{short_q}'")
                return frame_pat
    except Exception as e:
        print("  Pixabay video err:", short_q, repr(e))

    photo_jpg = os.path.join(work_dir, f"{tag}_photo.jpg")
    try:
        p_url = (
            "[https://pixabay.com/api/](https://pixabay.com/api/)"
            f"?key={api_key}&q={quote(short_q)}"
            "&image_type=photo&safesearch=true&per_page=6"
        )
        r = requests.get(p_url, timeout=10)
        r.raise_for_status()
        hits = r.json().get("hits", [])
        for hit in hits:
            img_url = hit.get("webformatURL") or hit.get("largeImageURL")
            if img_url and _download_valid_img(img_url, photo_jpg):
                im = Image.open(photo_jpg).convert("RGB")
                n_frames = int(clip_dur * 30)
                for f_i in range(n_frames):
                    frac = f_i / max(1, n_frames - 1)
                    zoom = 1.0 + 0.08 * math.sin(frac * math.pi)
                    sw, sh = int(w * zoom), int(h * zoom)
                    sc = max(sw / im.width, sh / im.height)
                    rw = max(1, int(im.width * sc))
                    rh = max(1, int(im.height * sc))
                    big = im.resize((rw, rh), Image.Resampling.LANCZOS)
                    x0 = (rw - sw) // 2
                    y0 = (rh - sh) // 2
                    sub = big.crop((x0, y0, x0 + sw, y0 + sh)).resize(
                        (w, h), Image.Resampling.LANCZOS
                    )
                    out_f = os.path.join(
                        work_dir, f"{tag}_frames_{f_i+1:04d}.png"
                    )
                    sub.save(out_f)
                return frame_pat
    except Exception as e:
        print("  Pixabay photo err:", short_q, repr(e))
    return None


def make_madinah_background() -> Image.Image:
    base = Image.new("RGB", (W, H), (10, 42, 36))
    draw = ImageDraw.Draw(base)
    for y in range(H):
        t = y / H
        r = int(10 + 8 * t)
        g = int(46 + 34 * math.sin(t * math.pi) - 10 * t)
        b = int(38 + 26 * t)
        draw.line([(0, y), (W, y)], fill=(r, g, b))
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow)
    gdraw.ellipse([120, 120, 960, 620], fill=(212, 175, 55, 42))
    gdraw.ellipse([60, 760, 1020, 1620], fill=(28, 128, 96, 55))
    blurred = glow.filter(ImageFilter.GaussianBlur(95))
    return Image.alpha_composite(base.convert("RGBA"), blurred).convert("RGB")


def draw_soft_card(
    canvas_rgba: Image.Image,
    box: list[int],
    radius: int,
    fill,
    outline,
    width: int = 3,
):
    layer = Image.new("RGBA", canvas_rgba.size, (0, 0, 0, 0))
    ImageDraw.Draw(layer).rounded_rectangle(
        box, radius=radius, fill=fill, outline=outline, width=width
    )
    canvas_rgba.alpha_composite(layer)


def render_base_card_png(
    item: dict,
    out_png: str,
    timer_num: int | None = None,
    show_answer: bool = False,
) -> str:
    bg = make_madinah_background().convert("RGBA")
    timer_font = get_latin_font(54)
    draw_soft_card(
        bg, [330, 106, 750, 164], 29, (20, 62, 52, 238), (218, 178, 76, 220), 2
    )
    draw_soft_card(
        bg,
        [58, 192, 1022, 588],
        34,
        (252, 250, 244, 252),
        (214, 176, 82, 210),
        3,
    )

    if timer_num is not None and not show_answer:
        bx1, by1, bx2, by2 = 84, 616, 996, 650
        draw_soft_card(
            bg,
            [bx1, by1, bx2, by2],
            17,
            (18, 56, 48, 230),
            (214, 176, 82, 140),
            2,
        )
        ratio = max(0.06, min(1.0, timer_num / 5.0))
        fw = max(24, int((bx2 - bx1 - 10) * ratio))
        ImageDraw.Draw(bg).rounded_rectangle(
            [bx1 + 5, by1 + 5, bx1 + 5 + fw, by2 - 5],
            radius=12,
            fill=(226, 182, 72, 255),
        )

    start_y, row_h, gap = 678, 192, 22
    correct_idx = item.get("correct_index", 0)
    for idx in range(3):
        y1 = start_y + idx * (row_h + gap)
        is_win = show_answer and (idx == correct_idx)
        fill_c = (255, 247, 204, 255) if is_win else (252, 250, 244, 248)
        out_c = (46, 175, 102, 255) if is_win else (214, 176, 82, 165)
        bw = 4 if is_win else 3
        draw_soft_card(bg, [58, y1, 1022, y1 + row_h], 28, fill_c, out_c, bw)

    if timer_num is not None and not show_answer:
        draw_soft_card(
            bg,
            [445, 1326, 635, 1426],
            28,
            (16, 52, 44, 245),
            (226, 182, 72, 235),
            3,
        )
        ImageDraw.Draw(bg).text(
            (540, 1376),
            str(timer_num),
            fill=(248, 212, 92, 255),
            font=timer_font,
            anchor="mm",
        )

    if show_answer and item.get("answer_label"):
        draw_soft_card(
            bg,
            [58, 1326, 1022, 1426],
            28,
            (20, 118, 72, 250),
            (232, 194, 88, 240),
            3,
        )

    bg.convert("RGB").save(out_png)
    return out_png


def render_slot_clip_with_ffmpeg(
    base_png: str,
    item: dict,
    clip_patterns: list[str | None],
    mask_png: str,
    dur: float,
    out_mp4: str,
    work_dir: str,
    tag: str,
    show_answer: bool = False,
):
    thumb_w, thumb_h = 204, 160
    start_y, row_h, gap = 678, 192, 22
    correct_idx = item.get("correct_index", 0)

    inputs = ["-loop", "1", "-i", base_png]
    filter_parts = [f"[0:v]scale={W}:{H},fps=30,format=rgba[bg0]"]
    cur_label = "bg0"
    next_idx = 1

    for idx in range(3):
        pat = clip_patterns[idx]
        if pat:
            thumb_x = 78
            thumb_y = start_y + idx * (row_h + gap) + 16
            inputs.extend(["-stream_loop", "-1", "-framerate", "30", "-i", pat])
            v_in = f"{next_idx}:v"
            next_idx += 1
            inputs.extend(["-loop", "1", "-i", mask_png])
            m_in = f"{next_idx}:v"
            next_idx += 1
            filter_parts.append(
                f"[{v_in}]scale={thumb_w}:{thumb_h},format=rgba"
                f"[{m_in}]alphamerge[optc{idx}]"
            )
            filter_parts.append(
                f"[{cur_label}][optc{idx}]overlay={thumb_x}:{thumb_y}"
                f":shortest=1[bg_opt{idx}]"
            )
            cur_label = f"bg_opt{idx}"

    badge_font = get_latin_font(34)
    for idx in range(3):
        thumb_x = 78
        thumb_y = start_y + idx * (row_h + gap) + 16
        is_win = show_answer and (idx == correct_idx)
        badge_img = Image.new("RGBA", (46, 42), (0, 0, 0, 0))
        bdr = ImageDraw.Draw(badge_img)
        b_fill = (22, 122, 74, 255) if is_win else (18, 54, 46, 245)
        bdr.rounded_rectangle(
            [0, 0, 46, 42],
            radius=11,
            fill=b_fill,
            outline=(226, 182, 72, 220),
            width=2,
        )
        bdr.text(
            (23, 21),
            ["A", "B", "C"][idx],
            fill=(255, 248, 220, 255),
            font=badge_font,
            anchor="mm",
        )
        b_png = os.path.join(work_dir, f"{tag}_badge_{idx}.png")
        badge_img.save(b_png)
        inputs.extend(["-loop", "1", "-i", b_png])
        b_in = f"{next_idx}:v"
        next_idx += 1
        filter_parts.append(
            f"[{cur_label}][{b_in}]overlay={thumb_x + 10}:{thumb_y + 10}"
            f":shortest=1[bg_b{idx}]"
        )
        cur_label = f"bg_b{idx}"

    font_arg = esc_dt(URDU_FONT_FILE)
    text_steps = [f"[{cur_label}]format=yuv420p[v_pre]"]
    t_cur = "v_pre"

    tag_esc = esc_dt("مدینہ کوئز")
    text_steps.append(
        f"[{t_cur}]drawtext=fontfile='{font_arg}':text='{tag_esc}':"
        "fontcolor=#F5DF98:fontsize=34:x=(w-text_w)/2:y=135-text_h/2[v_tag]"
    )
    t_cur = "v_tag"

    q_lines = [ln.strip() for ln in item["question"].split("\n") if ln.strip()]
    if len(q_lines) == 1:
        q_pos = [(q_lines[0], 390)]
    else:
        q_pos = [(q_lines[0], 338), (q_lines[1], 442)]

    for q_i, (ql, yp) in enumerate(q_pos):
        q_esc = esc_dt(ql)
        text_steps.append(
            f"[{t_cur}]drawtext=fontfile='{font_arg}':text='{q_esc}':"
            f"fontcolor=#132420:fontsize=68:x=(w-text_w)/2:y={yp}-text_h/2[v_q{q_i}]"
        )
        t_cur = f"v_q{q_i}"

    for idx, (_, _, lbl) in enumerate(item["options"][:3]):
        yc = start_y + idx * (row_h + gap) + row_h // 2
        o_esc = esc_dt(lbl.strip())
        text_steps.append(
            f"[{t_cur}]drawtext=fontfile='{font_arg}':text='{o_esc}':"
            f"fontcolor=#132420:fontsize=56:x=984-text_w:y={yc}-text_h/2[v_o{idx}]"
        )
        t_cur = f"v_o{idx}"

    if show_answer and item.get("answer_label"):
        a_esc = esc_dt(item["answer_label"].strip())
        text_steps.append(
            f"[{t_cur}]drawtext=fontfile='{font_arg}':text='{a_esc}':"
            "fontcolor=#FFFDF5:fontsize=46:x=(w-text_w)/2:y=1376-text_h/2[v_out]"
        )
        t_cur = "v_out"

    fc_str = ";".join(filter_parts + text_steps)
    cmd = (
        ["ffmpeg", "-y"]
        + inputs
        + [
            "-filter_complex",
            fc_str,
            "-map",
            f"[{t_cur}]",
            "-t",
            f"{dur:.3f}",
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "21",
            out_mp4,
        ]
    )
    run_cmd(cmd)


async def _tts_save(text: str, out_mp3: str):
    for voice in ["ur-PK-AsadNeural", "ur-PK-UzmaNeural"]:
        try:
            comm = edge_tts.Communicate(
                text, voice=voice, rate="+0%", pitch="-2Hz"
            )
            await asyncio.wait_for(comm.save(out_mp3), timeout=20)
            if os.path.exists(out_mp3) and os.path.getsize(out_mp3) > 400:
                return
        except Exception as e:
            print("TTS retry:", voice, e)


def _mp3_to_samples(
    mp3_path: str, sr: int, work_dir: str, tag: str
) -> list[float]:
    if not (
        HAS_TTS
        and os.path.exists(mp3_path)
        and os.path.getsize(mp3_path) > 400
    ):
        return []
    wav_tmp = os.path.join(work_dir, f"{tag}_tmp.wav")
    try:
        run_cmd([
            "ffmpeg",
            "-y",
            "-i",
            mp3_path,
            "-ar",
            str(sr),
            "-ac",
            "1",
            "-f",
            "wav",
            wav_tmp,
        ])
        with wave.open(wav_tmp, "rb") as wf:
            n = wf.getnframes()
            raw = struct.unpack(f"<{n}h", wf.readframes(n))
            return [(x / 32768.0) * 0.96 for x in raw]
    except Exception as e:
        print("WAV decode err:", tag, e)
        return []


def build_question_track(
    item: dict, out_wav: str, work_dir: str
) -> tuple[str, float, float, float]:
    sr = 44100
    base = os.path.basename(out_wav)
    q_samples, a_samples = [], []

    q_txt = item.get("question_speech", "").strip()
    if HAS_TTS and q_txt:
        q_mp3 = os.path.join(work_dir, f"{base}_q.mp3")
        asyncio.run(_tts_save(q_txt, q_mp3))
        q_samples = _mp3_to_samples(q_mp3, sr, work_dir, f"{base}_q")
    intro_dur = max(3.0, len(q_samples) / sr + 0.25)

    a_txt = item.get("answer_speech", item.get("answer_label", "")).strip()
    if HAS_TTS and a_txt:
        a_mp3 = os.path.join(work_dir, f"{base}_a.mp3")
        asyncio.run(_tts_save(a_txt, a_mp3))
        a_samples = _mp3_to_samples(a_mp3, sr, work_dir, f"{base}_a")

    buzz_dur = 0.8
    ans_dur = max(2.2, buzz_dur + len(a_samples) / sr + 0.35)
    timer_dur = 5.0
    total_dur = intro_dur + timer_dur + ans_dur
    samples = [0.0] * int(total_dur * sr)

    for i, val in enumerate(q_samples):
        if i < len(samples):
            samples[i] += val

    for sec_i in range(5):
        s_i = int((intro_dur + sec_i) * sr)
        for k in range(int(0.06 * sr)):
            if s_i + k < len(samples):
                t_rel = k / sr
                env = math.exp(-k / (0.016 * sr))
                w1 = 0.34 * env * math.sin(2 * math.pi * 1650 * t_rel)
                w2 = 0.16 * env * math.sin(2 * math.pi * 680 * t_rel)
                samples[s_i + k] += w1 + w2

    b_start_i = int((intro_dur + timer_dur) * sr)
    b_len = int(buzz_dur * sr)
    for k in range(b_len):
        if b_start_i + k < len(samples):
            t_rel = k / sr
            f_in = min(1.0, k / (0.015 * sr))
            f_out = min(1.0, (b_len - k) / (0.06 * sr))
            fade = f_in * f_out
            tone_a = 0.28 * math.sin(2 * math.pi * 660 * t_rel)
            tone_b = 0.11 * math.sin(2 * math.pi * 1320 * t_rel)
            samples[b_start_i + k] += (tone_a + tone_b) * fade

    a_start_i = int((intro_dur + timer_dur + buzz_dur + 0.1) * sr)
    for i, val in enumerate(a_samples):
        if a_start_i + i < len(samples):
            samples[a_start_i + i] += val

    with wave.open(out_wav, "wb") as out_wf:
        out_wf.setnchannels(2)
        out_wf.setsampwidth(2)
        out_wf.setframerate(sr)
        packed = bytearray()
        for s in samples:
            iv = int(max(-0.98, min(0.98, s)) * 32767)
            packed.extend(struct.pack("<hh", iv, iv))
        out_wf.writeframes(packed)

    return out_wav, intro_dur, timer_dur, ans_dur


def main():
    work_dir = os.path.abspath("quiz_build")
    os.makedirs(work_dir, exist_ok=True)
    print("Starting islamic_reel.py ->", FINAL_MP4)
    quiz_items = generate_gemini_quiz()
    mask_png = build_rounded_mask_png(
        204, 160, 20, os.path.join(work_dir, "thumb_mask.png")
    )
    video_parts, audio_parts, total_video_sec = [], [], 0.0

    for q_idx, item in enumerate(quiz_items[:2]):
        print(f"Building Q{q_idx+1}...")
        clip_patterns
