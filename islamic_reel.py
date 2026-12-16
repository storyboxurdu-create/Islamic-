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
        "question_speech": "زندگی کی آخری ساعتوں میں انسان کو کیا یاد آتا ہے؟ دولت، رشتے، یا غلطیاں؟",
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
        "question_speech": "اللہ اپنے بندے سے کب سب سے زیادہ خوش ہوتا ہے؟ جب وہ سوتا ہے، کھیلتا ہے، یا توبہ کرتا ہے؟",
        "answer_speech": "درست جواب ہے: جب وہ توبہ کرتا ہے۔",
    },
]


def clean_ascii_url(raw: str) -> str:
    s = "".join(ch for ch in (raw or "") if ord(ch) < 128 and not ch.isspace())
    idx_https = s.find("https://")
    idx_http = s.find("http://")
    if idx_https != -1:
        s = s[idx_https:]
    elif idx_http != -1:
        s = s[idx_http:]
    return s


def discover_urdu_font() -> str:
    preferred = [
        "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansArabic-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf",
    ]
    for p in preferred:
        if os.path.exists(p):
            return p
    try:
        out = subprocess.check_output(
            ["fc-list", ":lang=ur", "file"], text=True, stderr=subprocess.DEVNULL
        )
        for line in out.splitlines():
            p = line.split(":")[0].strip()
            if p and os.path.exists(p) and p.lower().endswith((".ttf", ".otf")):
                return p
    except Exception:
        pass
    return "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


URDU_FONT_FILE = discover_urdu_font()


def get_latin_font(size: int) -> ImageFont.FreeTypeFont:
    for p in [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
    ]:
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def escape_drawtext(s: str) -> str:
    return (
        s.replace("\\", "\\\\")
        .replace(":", "\\:")
        .replace("'", "\\'")
        .replace("%", "\\%")
        .replace("[", "\\[") .replace("]", "\\]")
    )


def run_cmd(cmd: list[str]):
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        print("CMD FAILED:", " ".join(cmd))
        print("STDERR:", res.stderr[-1500:])
        raise RuntimeError(f"Command failed with exit code {res.returncode}")


def load_history() -> list[str]:
    if os.path.exists(HISTORY_FILE):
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
    api_key = "".join(
        ch for ch in os.environ.get("GEMINI_API_KEY", "") if ord(ch) < 128 and not ch.isspace()
    )
    if not api_key:
        return FALLBACK_QUIZ

    used_questions = load_history()[-30:]
    avoid_text = "\n".join(f"- {q}" for q in used_questions)

    prompt = f"""
Generate 2 short, clear, engaging Islamic quiz questions in Urdu for a YouTube Short.
Rules:
- Use simple, natural Urdu (max 2 short lines per question, 1-3 Urdu words per option).
- Each option (A, B, C) must include 1-2 simple concrete English search words for stock videos/photos (e.g. "money", "family", "mosque", "quran", "sleep").
- Include correct_index (0, 1, or 2), answer_label in Urdu, question_speech (complete Urdu question + options), and answer_speech (clear Urdu answer).
- Avoid repeating these previous questions:
{avoid_text}

Return ONLY valid JSON list of 2 items:
[
  {{
    "question": "آسان اردو سوال سطر 1\\nسطر 2",
    "options": [
      ["A)", "simple word 1", "آسان آپشن 1"],
      ["B)", "simple word 2", "آسان آپشن 2"],
      ["C)", "simple word 3", "آسان آپشن 3"]
    ],
    "correct_index": 1,
    "answer_label": "درست جواب: آسان آپشن 2",
    "question_speech": "مکمل اردو سوال اور آپشنز؟",
    "answer_speech": "درست جواب ہے: آسان آپشن 2۔"
  }}
]
"""
    for model_name in ["gemini-2.5-flash", "gemini-2.0-flash"]:
        url = clean_ascii_url(
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{model_name}:generateContent?key={api_key}"
        )
        try:
            res = requests.post(
                url, json={"contents": [{"parts": [{"text": prompt}]}]}, timeout=25
            )
            res.raise_for_status()
            txt = res.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
            if txt.startswith("```"):
                txt = txt.strip("`")
                if txt.startswith("json"):
                    txt = txt[4:]
                txt = txt.strip()
            data = json.loads(txt)
            if isinstance(data, list) and len(data) >= 2:
                out = []
                for item in data[:2]:
                    opts = [
                        (str(o[0]), str(o[1]), str(o[2]))
                        for o in item.get("options", [])[:3]
                    ]
                    if len(opts) == 3 and item.get("question"):
                        out.append({
                            "question": str(item["question"]),
                            "options": opts,
                            "correct_index": int(item.get("correct_index", 0)) % 3,
                            "answer_label": str(item.get("answer_label", "")),
                            "question_speech": str(
                                item.get("question_speech", item["question"])
                            ),
                            "answer_speech": str(
                                item.get("answer_speech", item.get("answer_label", ""))
                            ),
                        })
                if len(out) == 2:
                    return out
        except Exception as e:
            print(f"Gemini error ({model_name}):", repr(e))
    return FALLBACK_QUIZ


def _download_valid_img(url: str, out_path: str, timeout: int = 14) -> bool:
    clean_url = clean_ascii_url(url)
    if not clean_url.startswith(("http://", "https://")):
        return False
    headers = {
        "User-Agent": (
            "IslamicQuizBot/1.0 ([https://example.com](https://example.com); contact@example.com) "
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"
        )
    }
    r = requests.get(clean_url, headers=headers, timeout=timeout, allow_redirects=True)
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


def _download_valid_video(url: str, out_path: str, timeout: int = 20) -> bool:
    clean_url = clean_ascii_url(url)
    if not clean_url.startswith(("http://", "https://")):
        return False
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
        )
    }
    r = requests.get(clean_url, headers=headers, timeout=timeout, allow_redirects=True)
    r.raise_for_status()
    if len(r.content) < 15000:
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


def _fetch_wikimedia_real_photo(short_q: str, out_path: str) -> bool:
    headers = {
        "User-Agent": (
            "IslamicQuizBot/1.0 ([https://example.com](https://example.com); contact@example.com) "
            "Mozilla/5.0"
        )
    }
    try:
        api_url = (
            "[https://commons.wikimedia.org/w/api.php?action=query&format=json](https://commons.wikimedia.org/w/api.php?action=query&format=json)"
            "&generator=search&gsrnamespace=6&gsrlimit=8&prop=imageinfo"
            "&iiprop=url&iiurlwidth=480&gsrsearch=" + quote(short_q)
        )
        r = requests.get(api_url, headers=headers, timeout=14)
        r.raise_for_status()
        pages = (r.json().get("query") or {}).get("pages") or {}
        for _, pdata in pages.items():
            infos = pdata.get("imageinfo") or []
            for info in infos:
                cand = info.get("thumburl") or info.get("url")
                if cand and _download_valid_img(cand, out_path):
                    return True
    except Exception as e:
        print("  Wikimedia photo err:", short_q, repr(e))
    return False


def build_rounded_mask_png(w: int, h: int, radius: int, out_png: str) -> str:
    mask = Image.new("L", (w, h), 0)
    mdraw = ImageDraw.Draw(mask)
    mdraw.rounded_rectangle([0, 0, w, h], radius=radius, fill=255)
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
    api_key = clean_ascii_url(os.environ.get("PIXABAY_API_KEY", ""))
    cleaned_q = re.sub(r"[^A-Za-z\s]+", " ", query or "").strip()
    words = [w_item for w_item in cleaned_q.split() if len(w_item) >= 2]
    short_q = " ".join(words[:2])
    print(f"Media[{tag}] q='{short_q}' key_len={len(api_key)}")
    if not short_q:
        return None

    raw_mp4 = os.path.join(work_dir, f"{tag}_raw.mp4")
    got_video = False
    pixabay_400 = False

    if api_key:
        try:
            q_enc = quote(short_q)
            v_url = clean_ascii_url(
                "[https://pixabay.com/api/videos/?key=](https://pixabay.com/api/videos/?key=)"
                + api_key
                + "&q="
                + q_enc
                + "&safesearch=true&per_page=5"
            )
            r = requests.get(v_url, timeout=12)
            r.raise_for_status()
            hits = r.json().get("hits", [])
            print(f"  Pixabay video hits={len(hits)} for '{short_q}'")
            for hit in hits:
                vids = hit.get("videos", {})
                candidate = (
                    (vids.get("tiny") or {}).get("url")
                    or (vids.get("small") or {}).get("url")
                    or (vids.get("medium") or {}).get("url")
                )
                if candidate and _download_valid_video(candidate, raw_mp4):
                    got_video = True
                    break
        except Exception as e:
            if "400" in str(e):
                pixabay_400 = True
            print("  Pixabay video err:", short_q, repr(e))

    if got_video:
        try:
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
                os.path.join(work_dir, f"{tag}_frames_%04d.png"),
            ])
            return os.path.join(work_dir, f"{tag}_frames_%04d.png")
        except Exception as e:
            print("  Video frame extract err:", short_q, repr(e))

    photo_jpg = os.path.join(work_dir, f"{tag}_photo.jpg")
    got_photo = False
    if api_key and not pixabay_400:
        try:
            q_enc = quote(short_q)
            p_url = clean_ascii_url(
                "[https://pixabay.com/api/?key=](https://pixabay.com/api/?key=)"
                + api_key
                + "&q="
                + q_enc
                + "&image_type=photo&safesearch=true&per_page=6"
            )
            r = requests.get(p_url, timeout=10)
            r.raise_for_status()
            hits = r.json().get("hits", [])
            print(f"  Pixabay photo hits={len(hits)} for '{short_q}'")
            for hit in hits:
                img_url = hit.get("webformatURL") or hit.get("largeImageURL")
                if img_url and _download_valid_img(img_url, photo_jpg):
                    got_photo = True
                    break
        except Exception as e:
            print("  Pixabay photo err:", short_q, repr(e))

    if not got_photo:
        got_photo = _fetch_wikimedia_real_photo(short_q, photo_jpg)

    if got_photo and os.path.exists(photo_jpg):
        im = Image.open(photo_jpg).convert("RGB")
        n_frames = int(clip_dur * 30)
        for f_i in range(n_frames):
            t_frac = f_i / max(1, n_frames - 1)
            zoom = 1.0 + 0.08 * math.sin(t_frac * math.pi)
            sw, sh = int(w * zoom), int(h * zoom)
            sc = max(sw / im.width, sh / im.height)
            rw, rh = max(1, int(im.width * sc)), max(1, int(im.height * sc))
            resized = im.resize((rw, rh), Image.Resampling.LANCZOS)
            x0 = max(0, (rw - sw) // 2)
            y0 = max(0, (rh - sh) // 2)
            sub = resized.crop((x0, y0, x0 + sw, y0 + sh)).resize(
                (w, h), Image.Resampling.LANCZOS
            )
            sub.save(os.path.join(work_dir, f"{tag}_frames_{f_i+1:04d}.png"))
        return os.path.join(work_dir, f"{tag}_frames_%04d.png")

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
    glow = glow.filter(ImageFilter.GaussianBlur(95))
    composed = Image.alpha_composite(base.convert("RGBA"), glow)

    arch = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    adraw = ImageDraw.Draw(arch)
    for offset_x, arch_w, arch_top, alpha in [
        (220, 640, 1460, 26),
        (50, 320, 1560, 20),
        (710, 320, 1560, 20),
    ]:
        adraw.pieslice(
            [offset_x, arch_top, offset_x + arch_w, arch_top + arch_w],
            180,
            360,
            fill=(235, 205, 110, alpha),
        )
        adraw.rectangle(
            [offset_x, arch_top + arch_w // 2, offset_x + arch_w, H],
            fill=(235, 205, 110, alpha),
        )
    arch = arch.filter(ImageFilter.GaussianBlur(12))
    return Image.alpha_composite(composed, arch).convert("RGB")


def draw_soft_card(
    canvas_rgba: Image.Image,
    box: list[int],
    radius: int,
    fill: tuple[int, int, int, int],
    outline: tuple[int, int, int, int],
    shadow_color: tuple[int, int, int, int] = (4, 16, 14, 115),
    width: int = 3,
):
    shadow = Image.new("RGBA", canvas_rgba.size, (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(shadow)
    sdraw.rounded_rectangle(
        [box[0], box[1] + 10, box[2], box[3] + 14],
        radius=radius,
        fill=shadow_color,
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(16))
    canvas_rgba.alpha_composite(shadow)

    layer = Image.new("RGBA", canvas_rgba.size, (0, 0, 0, 0))
    ldraw = ImageDraw.Draw(layer)
    ldraw.rounded_rectangle(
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
        bg,
        [330, 106, 750, 164],
        radius=29,
        fill=(20, 62, 52, 238),
        outline=(218, 178, 76, 220),
        shadow_color=(4, 16, 14, 90),
        width=2,
    )

    draw_soft_card(
        bg,
        [58, 192, 1022, 588],
        radius=34,
        fill=(252, 250, 244, 252),
        outline=(214, 176, 82, 210),
        shadow_color=(4, 16, 14, 120),
        width=3,
    )

    if timer_num is not None and not show_answer:
        bx1, by1, bx2, by2 = 84, 616, 996, 650
        draw_soft_card(
            bg,
            [bx1, by1, bx2, by2],
            radius=17,
            fill=(18, 56, 48, 230),
            outline=(214, 176, 82, 140),
            shadow_color=(4, 16, 14, 70),
            width=2,
        )
        frac = max(0.06, min(1.0, timer_num / 5.0))
        fw = max(24, int((bx2 - bx1 - 10) * frac))
        bdraw = ImageDraw.Draw(bg)
        bdraw.rounded_rectangle(
            [bx1 + 5, by1 + 5, bx1 + 5 + fw, by2 - 5],
            radius=12,
            fill=(226, 182, 72, 255),
        )

    start_y = 678
    row_h = 192
    gap = 22
    correct_idx = item.get("correct_index", 0)

    for idx in range(3):
        y1 = start_y + idx * (row_h + gap)
        y2 = y1 + row_h
        is_win = show_answer and (idx == correct_idx)

        if is_win:
            fill_col = (255, 247, 204, 255)
            out_col = (46, 175, 102, 255)
            b_w = 4
        else:
            fill_col = (252, 250, 244, 248)
            out_col = (214, 176, 82, 165)
            b_w = 3

        draw_soft_card(
            bg,
            [58, y1, 1022, y2],
            radius=28,
            fill=fill_col,
            outline=out_col,
            shadow_color=(4, 16, 14, 105),
            width=b_w,
        )

    if timer_num is not None and not show_answer:
        draw_soft_card(
            bg,
            [445, 1326, 635, 1426],
            radius=28,
            fill=(16, 52, 44, 245),
            outline=(226, 182, 72, 235),
            shadow_color=(4, 16, 14, 110),
            width=3,
        )
        fdraw = ImageDraw.Draw(bg)
        fdraw.text(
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
            radius=28,
            fill=(20, 118, 72, 250),
            outline=(232, 194, 88, 240),
            shadow_color=(4, 16, 14, 120),
            width=3,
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
    start_y = 678
    row_h = 192
    gap = 22
    correct_idx = item.get("correct_index", 0)

    inputs = ["-loop", "1", "-i", base_png]
    filter_parts = [f"[0:v]scale={W}:{H},fps=30,format=rgba[bg0]"]
    cur_label = "bg0"
    next_idx = 1

    for idx in range(3):
        thumb_x = 78
        thumb_y = start_y + idx * (row_h + gap) + 16
        pat = clip_patterns[idx]
        if pat:
            inputs.extend(["-stream_loop", "-1", "-framerate", "30", "-i", pat])
            v_in = f"{next_idx}:v"
            next_idx += 1
            inputs.extend(["-loop", "1", "-i", mask_png])
            m_in = f"{next_idx}:v"
            next_idx += 1

            t_clip = f"optc{idx}"
            out_mix = f"bg_opt{idx}"
            filter_parts.append(
                f"[{v_in}]scale={thumb_w}:{thumb_h},format=rgba[{m_in}]alphamerge[{t_clip}]"
            )
            filter_parts.append(
                f"[{cur_label}][{t_clip}]overlay={thumb_x}:{thumb_y}:shortest=1[{out_mix}]"
            )
            cur_label = out_mix

    badge_font = get_latin_font(34)
    for idx in range(3):
        thumb_x = 78
        thumb_y = start_y + idx * (row_h + gap) + 16
        is_win = show_answer and (idx == correct_idx)
        badge_img = Image.new("RGBA", (46, 42), (0, 0, 0, 0))
        bdr = ImageDraw.Draw(badge_img)
        bdr.rounded_rectangle(
            [0, 0, 46, 42],
            radius=11,
            fill=(22, 122, 74, 255) if is_win else (18, 54, 46, 245),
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
        out_b = f"bg_b{idx}"
        filter_parts.append(
            f"[{cur_label}][{b_in}]overlay={thumb_x + 10}:{thumb_y + 10}:shortest=1[{out_b}]"
        )
        cur_label = out_b

    font_arg = escape_drawtext(URDU_FONT_FILE)
    text_steps = [f"[{cur_label}]format=yuv420p[v_pre]"]
    t_cur = "v_pre"

    tag_txt = escape_drawtext("مدینہ کوئز")
    text_steps.append(
        f"[{t_cur}]drawtext=fontfile='{font_arg}':text='{tag_txt}':fontcolor=#F5DF98:fontsize=34:x=(w-text_w)/2:y=135-text_h/2[v_tag]"
    )
    t_cur = "v_tag"

    q_lines = [ln.strip() for ln in item["question"].split("\n") if ln.strip()]
    q_positions = (
        [(q_lines[0], 390)]
        if len(q_lines) == 1
        else [(q_lines[0], 338), (q_lines[1], 442)]
    )
    for q_i, (q_line, y_pos) in enumerate(q_positions):
        q_esc = escape_drawtext(q_line)
        nxt = f"v_q{q_i}"
        text_steps.append(
            f"[{t_cur}]drawtext=fontfile='{font_arg}':text='{q_esc}':fontcolor=#132420:fontsize=68:x=(w-text_w)/2:y={y_pos}-text_h/2[{nxt}]"
        )
        t_cur = nxt

    for idx, (_, _, label) in enumerate(item["options"][:3]):
        y_center = start_y + idx * (row_h + gap) + row_h // 2
        opt_esc = escape_drawtext(label.strip())
        nxt = f"v_o{idx}"
        text_steps.append(
            f"[{t_cur}]drawtext=fontfile='{font_arg}':text='{opt_esc}':fontcolor=#132420:fontsize=56:x=984-text_w:y={y_center}-text_h/2[{nxt}]"
        )
        t_cur = nxt

    if show_answer and item.get("answer_label"):
        ans_esc = escape_drawtext(item["answer_label"].strip())
        text_steps.append(
            f"[{t_cur}]drawtext=fontfile='{font_arg}':text='{ans_esc}':fontcolor=#FFFDF5:fontsize=46:x=(w-text_w)/2:y=1376-text_h/2[v_out]"
        )
        t_cur = "v_out"

    fc_expr = ";".join(filter_parts + text_steps)
    cmd = ["ffmpeg", "-y"] + inputs + [
        "-filter_complex",
        fc_expr,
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
    run_cmd(cmd)


async def _tts_save(text: str, out_mp3: str, rate: str = "+0%", pitch: str = "-2Hz"):
    for voice in ["ur-PK-AsadNeural", "ur-PK-UzmaNeural"]:
        try:
            comm = edge_tts.Communicate(text, voice=voice, rate=rate, pitch=pitch)
            await asyncio.wait_for(comm.save(out_mp3), timeout=20)
            if os.path.exists(out_mp3) and os.path.getsize(out_mp3) > 400:
                return
        except Exception as e:
            print("TTS retry:", voice, e)


def _mp3_to_mono_samples(
    mp3_path: str, sr: int, work_dir: str, tag: str
) -> list[float]:
    if not (
        HAS_TTS and os.path.exists(mp3_path) and os.path.getsize(mp3_path) > 400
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
        print("WAV decode error:", tag, e)
        return []


def build_dynamic_question_track(
    item: dict, out_wav: str, work_dir: str
) -> tuple[str, float, float, float]:
    sr = 44100
    base_name = os.path.basename(out_wav)

    q_speech = item.get("question_speech", "")
    a_speech = item.get("answer_speech", item.get("answer_label", ""))

    q_samples: list[float] = []
    if HAS_TTS and q_speech.strip():
        q_mp3 = os.path.join(work_dir, f"{base_name}_q.mp3")
        asyncio.run(_tts_save(q_speech, q_mp3, rate="+0%", pitch="-2Hz"))
        q_samples = _mp3_to_mono_samples(q_mp3, sr, work_dir, f"{base_name}_q")

    intro_dur = max(3.0, len(q_samples) / sr + 0.25)

    a_samples: list[float] = []
    if HAS_TTS and a_speech.strip():
        a_mp3 = os.path.join(work_dir, f"{base_name}_a.mp3")
        asyncio.run(_tts_save(a_speech, a_mp3, rate="+0%", pitch="-2Hz"))
        a_samples = _mp3_to_mono_samples(a_mp3, sr, work_dir, f"{base_name}_a")

    buzz_dur = 0.8
    ans_dur = max(2.2, buzz_dur + len(a_samples) / sr + 0.35)
    timer_dur = 5.0
    total_dur = intro_dur + timer_dur + ans_dur

    total_n = int(total_dur * sr)
    samples = [0.0] * total_n

    for i, val in enumerate(q_samples):
        if i < total_n:
            samples[i] += val

    timer_start = intro_dur
    for sec_i in range(5):
        t_s = timer_start + sec_i * 1.0
        s_i = int(t_s * sr)
        tick_len = int(0.06 * sr)
        for k in range(tick_len):
            pos = s_i + k
            if pos < total_n:
                t_rel = k / sr
                env = math.exp(-k / (0.016 * sr))
                snap = 0.34 * env * math.sin(2 * math.pi * 1650 * t_rel)
                body = 0.16 * env * math.sin(2 * math.pi * 680 * t_rel)
                samples[pos] += snap + body

    ans_start = intro_dur + timer_dur
    b_start_i = int(ans_start * sr)
    b_len = int(buzz_dur * sr)
    for k in range(b_len):
        pos = b_start_i + k
        if pos < total_n:
            t_rel = k / sr
            fade_in = min(1.0, k / (0.015 * sr))
            fade_out = min(1.0, (b_len - k) / (0.06 * sr))
            tone = 0.28 * math.sin(2 * math.pi * 660 * t_rel) + 0.11 * math.sin(
                2 * math.pi * 1320 * t_rel
            )
            samples[pos] += tone * fade_in * fade_out

    speech_a_start_i = int((ans_start + buzz_dur + 0.1) * sr)
    for i, val in enumerate(a_samples):
        pos = speech_a_start_i + i
        if pos < total_n:
            samples[pos] += val

    with wave.open(out_wav, "wb") as out_wf:
        out_wf.setnchannels(2)
        out_wf.setsampwidth(2)
        out_wf.setframerate(sr)
        packed = bytearray()
        for s in samples:
            clamped = max(-0.98, min(0.98, s))
            iv = int(clamped * 32767)
            rec = struct.pack("<hh", iv, iv)
            packed.extend(rec)
        out_wf.writeframes(packed)

    return out_wav, intro_dur, timer_dur, ans_dur


def main():
    work_dir = os.path.abspath("quiz_build")
    os.makedirs(work_dir, exist_ok=True)
    print("Starting islamic_reel.py ->", FINAL_MP4)
    print("Using Urdu font:", URDU_FONT_FILE)

    quiz_items = generate_gemini_quiz()
    print("Loaded quiz items:", len(quiz_items))

    mask_png = build_rounded_mask_png(
        204, 160, 20, os.path.join(work_dir, "thumb_mask.png")
    )

    video_parts = []
    audio_parts = []
    total_video_sec = 0.0

    for q_idx, item in enumerate(quiz_items[:2]):
        print(f"Building Q{q_idx+1}...")
        clip_patterns = []
        for o_idx, (_, photo_query, _) in enumerate(item["options"][:3]):
            clip_patterns.append(
                prepare_option_clip(
                    photo_query, work_dir, f"q{q_idx+1}_o{o_idx+1}"
                )
            )

        wav_p = os.path.join(work_dir, f"q{q_idx+1}_full.wav")
        _, intro_dur, timer_dur, ans_dur = build_dynamic_question_track(
            item, wav_p, work_dir
        )
        audio_parts.append(wav_p)
        total_video_sec += intro_dur + timer_dur + ans_dur

        slots = [
            ("q_intro", intro_dur, None, False),
            ("t_5", 1.0, 5, False),
            ("t_4", 1.0, 4, False),
            ("t_3", 1.0, 3, False),
            ("t_2", 1.0, 2, False),
            ("t_1", 1.0, 1, False),
            ("t_ans", ans_dur, None, True),
        ]

        for tag, dur, t_num, is_ans in slots:
            base_png = os.path.join(work_dir, f"q{q_idx+1}_{tag}_base.png")
            mp4_p = os.path.join(work_dir, f"q{q_idx+1}_{tag}.mp4")
            render_base_card_png(
                item, base_png, timer_num=t_num, show_answer=is_ans
            )
            render_slot_clip_with_ffmpeg(
                base_png,
                item,
                clip_patterns,
                mask_png,
                dur,
                mp4_p,
                work_dir,
                f"q{q_idx+1}_{tag}",
                show_answer=is_ans,
            )
            video_parts.append(mp4_p)

    v_list = os.path.join(work_dir, "v_list.txt")
    with open(v_list, "w", encoding="utf-8") as f:
        for vp in video_parts:
            f.write(f"file '{vp}'\n")

    a_list = os.path.join(work_dir, "a_list.txt")
    with open(a_list, "w", encoding="utf-8") as f:
        for ap in audio_parts:
            f.write(f"file '{ap}'\n")

    merged_v = os.path.join(work_dir, "merged_v.mp4")
    merged_a = os.path.join(work_dir, "merged_a.wav")

    run_cmd([
        "ffmpeg",
        "-y",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        v_list,
        "-c",
        "copy",
        merged_v,
    ])
    run_cmd([
        "ffmpeg",
        "-y",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        a_list,
        "-c",
        "copy",
        merged_a,
    ])

    final_dur = min(59.0, total_video_sec)
    run_cmd([
        "ffmpeg",
        "-y",
        "-i",
        merged_v,
        "-i",
        merged_a,
        "-t",
        f"{final_dur:.2f}",
        "-map",
        "0:v",
        "-map",
        "1:a",
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        FINAL_MP4,
    ])

    save_history([x["question"] for x in quiz_items[:2]])
    print(
        f"Successfully built {FINAL_MP4} ({final_dur:.1f}s,"
        f" {os.path.getsize(FINAL_MP4)} bytes)"
    )


if __name__ == "__main__":
    main()
