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
            ("A)", "money bag", "دولت"),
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
            ("A)", "sleep bed", "جب وہ سوتا ہے"),
            ("B)", "football", "جب وہ کھیلتا ہے"),
            ("C)", "mosque quran", "جب وہ توبہ کرتا ہے"),
        ],
        "correct_index": 2,
        "answer_label": "درست جواب: جب وہ توبہ کرتا ہے",
        "question_speech": "اللہ اپنے بندے سے کب سب سے زیادہ خوش ہوتا ہے؟ جب وہ سوتا ہے، کھیلتا ہے، یا توبہ کرتا ہے؟",
        "answer_speech": "درست جواب ہے: جب وہ توبہ کرتا ہے۔",
    },
]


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
        .replace("[", "\\[")
        .replace("]", "\\]")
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
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        return FALLBACK_QUIZ

    used_questions = load_history()[-30:]
    avoid_text = "\n".join(f"- {q}" for q in used_questions)

    prompt = f"""
Generate 2 short, clear, engaging Islamic quiz questions in Urdu for a YouTube Short.
Rules:
- Use simple, natural Urdu (max 2 short lines per question, 1-3 Urdu words per option).
- Each option (A, B, C) must include 1-2 simple English search words for Pixabay (e.g. "money", "family", "mosque", "quran", "sleep").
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
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key={api_key}"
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
        print("Gemini error, using fallback:", e)
    return FALLBACK_QUIZ


def _download_valid_img(url: str, out_path: str, timeout: int = 14) -> bool:
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
        )
    }
    r = requests.get(url, headers=headers, timeout=timeout)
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


def _make_thumb_gradient(
    w: int, h: int, top_col: tuple[int, int, int], bot_col: tuple[int, int, int]
) -> Image.Image:
    im = Image.new("RGB", (w, h), top_col)
    dr = ImageDraw.Draw(im)
    for y in range(h):
        t = y / max(1, h - 1)
        r = int(top_col[0] + (bot_col[0] - top_col[0]) * t)
        g = int(top_col[1] + (bot_col[1] - top_col[1]) * t)
        b = int(top_col[2] + (bot_col[2] - top_col[2]) * t)
        dr.line([(0, y), (w, y)], fill=(r, g, b))
    return im


def build_clean_sticker_thumb(
    query: str, urdu_label: str, out_path: str, w: int = 260, h: int = 190
) -> str:
    low = f"{query} {urdu_label}".lower()
    cx, cy = w // 2, h // 2 + 6

    if any(k in low for k in ["money", "cash", "coin", "دولت", "پیسہ", "مال"]):
        img = _make_thumb_gradient(w, h, (232, 248, 238), (206, 234, 216))
        draw = ImageDraw.Draw(img)
        draw.ellipse([cx - 64, cy + 44, cx + 64, cy + 60], fill=(162, 198, 174))
        for bx_off, by_off, col in [
            (-22, -56, (58, 152, 82)),
            (4, -62, (82, 176, 102)),
            (-8, -48, (108, 198, 126)),
        ]:
            draw.rounded_rectangle(
                [cx + bx_off, cy + by_off, cx + bx_off + 38, cy + by_off + 24],
                radius=5,
                fill=col,
                outline=(24, 72, 38),
                width=2,
            )
            draw.ellipse(
                [cx + bx_off + 13, cy + by_off + 6, cx + bx_off + 25, cy + by_off + 18],
                fill=(228, 250, 234),
            )
        draw.ellipse(
            [cx - 48, cy - 22, cx + 48, cy + 54],
            fill=(178, 124, 62),
            outline=(78, 48, 20),
            width=3,
        )
        draw.ellipse([cx - 34, cy - 12, cx + 18, cy + 40], fill=(214, 162, 96))
        draw.ellipse([cx - 24, cy - 4, cx + 8, cy + 28], fill=(234, 188, 124))
        draw.rounded_rectangle(
            [cx - 24, cy - 30, cx + 24, cy - 14],
            radius=7,
            fill=(164, 38, 48),
            outline=(86, 20, 26),
            width=2,
        )
        f = get_latin_font(38)
        draw.text((cx + 2, cy + 18), "$", fill=(68, 42, 16), font=f, anchor="mm")

    elif any(k in low for k in ["family", "parent", "love", "رشتے", "ماں", "باپ", "ملاقات"]):
        img = _make_thumb_gradient(w, h, (255, 245, 236), (245, 228, 214))
        draw = ImageDraw.Draw(img)
        draw.ellipse([cx - 92, cy + 46, cx + 92, cy + 60], fill=(214, 194, 178))
        members = [
            (-68, -16, 12, 26, (54, 126, 214), (42, 60, 106)),
            (-40, -32, 14, 34, (224, 88, 124), (56, 68, 122)),
            (-13, -12, 10, 20, (242, 168, 44), (48, 82, 142)),
            (14, -32, 14, 34, (42, 158, 108), (44, 64, 108)),
            (41, -18, 12, 26, (148, 92, 214), (58, 66, 118)),
            (66, -12, 11, 22, (232, 118, 48), (52, 72, 128)),
        ]
        for mx, my, rad, bh, shirt_col, pant_col in members:
            draw.ellipse(
                [cx + mx - rad, cy + my - rad, cx + mx + rad, cy + my + rad],
                fill=(244, 196, 158),
                outline=(48, 38, 30),
                width=2,
            )
            draw.pieslice(
                [cx + mx - rad, cy + my - rad - 2, cx + mx + rad, cy + my + 2],
                180,
                360,
                fill=(52, 36, 28),
            )
            s_top = cy + my + rad + 1
            draw.rounded_rectangle(
                [cx + mx - rad - 2, s_top, cx + mx + rad + 2, s_top + bh],
                radius=7,
                fill=shirt_col,
                outline=(38, 42, 50),
                width=2,
            )
            p_top = s_top + bh - 2
            draw.rectangle(
                [cx + mx - rad + 1, p_top, cx + mx - 1, p_top + 13], fill=pant_col
            )
            draw.rectangle(
                [cx + mx + 1, p_top, cx + mx + rad - 1, p_top + 13], fill=pant_col
            )

    elif any(k in low for k in ["mistake", "error", "غلطیاں", "گناہ", "غلط"]):
        img = _make_thumb_gradient(w, h, (242, 245, 250), (222, 228, 238))
        draw = ImageDraw.Draw(img)
        draw.ellipse([cx - 60, cy + 44, cx + 60, cy + 58], fill=(186, 194, 208))
        draw.ellipse(
            [cx - 16, cy - 50, cx + 16, cy - 18],
            fill=(228, 232, 240),
            outline=(68, 74, 86),
            width=2,
        )
        draw.rounded_rectangle(
            [cx - 20, cy - 16, cx + 20, cy + 22],
            radius=10,
            fill=(228, 232, 240),
            outline=(68, 74, 86),
            width=2,
        )
        draw.rounded_rectangle(
            [cx - 15, cy + 20, cx - 3, cy + 50],
            radius=5,
            fill=(196, 202, 214),
            outline=(68, 74, 86),
            width=2,
        )
        draw.rounded_rectangle(
            [cx + 3, cy + 20, cx + 15, cy + 50],
            radius=5,
            fill=(196, 202, 214),
            outline=(68, 74, 86),
            width=2,
        )
        draw.ellipse(
            [cx - 70, cy - 54, cx - 30, cy - 14],
            fill=(38, 178, 82),
            outline=(18, 92, 42),
            width=2,
        )
        draw.line(
            [(cx - 59, cy - 34), (cx - 52, cy - 26), (cx - 40, cy - 44)],
            fill=(255, 255, 255),
            width=4,
        )
        draw.ellipse(
            [cx + 30, cy - 54, cx + 70, cy - 14],
            fill=(222, 50, 62),
            outline=(118, 20, 28),
            width=2,
        )
        draw.line(
            [(cx + 40, cy - 44), (cx + 60, cy - 24)],
            fill=(255, 255, 255),
            width=4,
        )
        draw.line(
            [(cx + 60, cy - 44), (cx + 40, cy - 24)],
            fill=(255, 255, 255),
            width=4,
        )

    elif any(k in low for k in ["forgive", "dua", "pray", "sorry", "معافی", "دعا", "توبہ"]):
        img = _make_thumb_gradient(w, h, (255, 250, 230), (246, 234, 196))
        draw = ImageDraw.Draw(img)
        draw.ellipse([cx - 54, cy - 44, cx + 54, cy + 48], fill=(255, 232, 148))
        for hx1, hy1, hx2, hy2 in [
            (cx - 34, cy - 28, cx - 10, cy + 44),
            (cx + 10, cy - 28, cx + 34, cy + 44),
            (cx - 44, cy + 12, cx - 18, cy + 48),
            (cx + 18, cy + 12, cx + 44, cy + 48),
        ]:
            draw.rounded_rectangle(
                [hx1, hy1, hx2, hy2],
                radius=9,
                fill=(246, 208, 76),
                outline=(68, 54, 24),
                width=2,
            )

    elif any(k in low for k in ["mosque", "masjid", "quran", "prayer", "مسجد", "نماز"]):
        img = _make_thumb_gradient(w, h, (226, 246, 238), (198, 232, 218))
        draw = ImageDraw.Draw(img)
        draw.pieslice(
            [cx - 48, cy - 38, cx + 48, cy + 38],
            180,
            360,
            fill=(18, 128, 88),
            outline=(12, 82, 56),
            width=2,
        )
        draw.rectangle(
            [cx - 48, cy - 2, cx + 48, cy + 36],
            fill=(248, 244, 234),
            outline=(132, 138, 132),
            width=2,
        )
        draw.polygon(
            [(cx - 24, cy + 44), (cx + 24, cy + 44), (cx + 12, cy + 20), (cx - 12, cy + 20)],
            fill=(154, 102, 46),
        )
        draw.polygon(
            [(cx - 34, cy + 12), (cx, cy + 22), (cx, cy + 36), (cx - 34, cy + 26)],
            fill=(255, 253, 244),
            outline=(116, 116, 116),
        )
        draw.polygon(
            [(cx + 34, cy + 12), (cx, cy + 22), (cx, cy + 36), (cx + 34, cy + 26)],
            fill=(255, 253, 244),
            outline=(116, 116, 116),
        )

    elif any(k in low for k in ["sleep", "bed", "night", "سوتا", "نیند"]):
        img = _make_thumb_gradient(w, h, (226, 236, 252), (198, 216, 244))
        draw = ImageDraw.Draw(img)
        draw.rectangle([cx - 54, cy + 24, cx + 54, cy + 42], fill=(116, 72, 38))
        draw.rectangle([cx - 54, cy - 16, cx - 42, cy + 42], fill=(116, 72, 38))
        draw.rounded_rectangle(
            [cx - 40, cy - 4, cx - 12, cy + 10],
            radius=4,
            fill=(250, 252, 255),
            outline=(152, 168, 190),
            width=2,
        )
        draw.rounded_rectangle(
            [cx - 42, cy + 6, cx + 52, cy + 26],
            radius=6,
            fill=(44, 112, 206),
        )
        draw.ellipse([cx + 18, cy - 54, cx + 52, cy - 20], fill=(242, 192, 56))
        draw.ellipse([cx + 28, cy - 58, cx + 58, cy - 28], fill=(222, 232, 248))

    elif any(k in low for k in ["football", "ball", "sport", "play", "کھیلتا", "کھیل"]):
        img = _make_thumb_gradient(w, h, (230, 246, 234), (202, 232, 212))
        draw = ImageDraw.Draw(img)
        draw.ellipse([cx - 44, cy + 38, cx + 44, cy + 50], fill=(168, 204, 178))
        r = 40
        draw.ellipse(
            [cx - r, cy - r, cx + r, cy + r],
            fill=(254, 254, 254),
            outline=(48, 54, 64),
            width=2,
        )
        draw.regular_polygon((cx, cy, 14), 5, fill=(42, 48, 56))
        for ang_deg in range(0, 360, 72):
            rad = math.radians(ang_deg)
            x1 = cx + 14 * math.cos(rad)
            y1 = cy + 14 * math.sin(rad)
            x2 = cx + (r - 2) * math.cos(rad)
            y2 = cy + (r - 2) * math.sin(rad)
            draw.line([(x1, y1), (x2, y2)], fill=(42, 48, 56), width=2)

    else:
        img = _make_thumb_gradient(w, h, (234, 246, 241), (208, 230, 221))
        draw = ImageDraw.Draw(img)
        draw.ellipse(
            [cx - 40, cy - 40, cx + 40, cy + 40],
            fill=(248, 252, 250),
            outline=(24, 112, 80),
            width=3,
        )
        draw.ellipse([cx - 11, cy - 11, cx + 11, cy + 11], fill=(24, 112, 80))

    img = img.filter(ImageFilter.SMOOTH)
    img.save(out_path, "JPEG", quality=92)
    return out_path


def fetch_option_photo(query: str, urdu_label: str, out_path: str) -> str:
    api_key = os.environ.get("PIXABAY_API_KEY", "").strip()
    cleaned_q = re.sub(r"[^A-Za-z\s]+", " ", query or "").strip()
    words = [w for w in cleaned_q.split() if len(w) >= 2]
    short_q = " ".join(words[:2])

    if api_key and short_q:
        try:
            url = (
                f"[https://pixabay.com/api/?key=](https://pixabay.com/api/?key=){api_key}"
                f"&q={quote(short_q)}&image_type=photo&safesearch=true&per_page=6"
            )
            r = requests.get(url, timeout=10)
            r.raise_for_status()
            hits = r.json().get("hits", [])
            for hit in hits:
                img_url = hit.get("webformatURL") or hit.get("largeImageURL")
                if img_url and _download_valid_img(img_url, out_path):
                    return out_path
        except Exception as e:
            print("Pixabay skip:", short_q, e)

    return build_clean_sticker_thumb(query, urdu_label, out_path)


def fit_rounded_photo(path: str, w: int, h: int, radius: int = 20) -> Image.Image:
    im = Image.open(path).convert("RGB")
    scale = max(w / im.width, h / im.height)
    nw, nh = max(1, int(im.width * scale)), max(1, int(im.height * scale))
    im = im.resize((nw, nh), Image.Resampling.LANCZOS)
    x0 = max(0, (nw - w) // 2)
    y0 = max(0, (nh - h) // 2)
    cropped = im.crop((x0, y0, x0 + w, y0 + h)).convert("RGBA")

    mask = Image.new("L", (w, h), 0)
    mdraw = ImageDraw.Draw(mask)
    mdraw.rounded_rectangle([0, 0, w, h], radius=radius, fill=255)
    cropped.putalpha(mask)
    return cropped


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

    layer = Image.new("RGBA", canvas_rgba.size, (0, 0, 0
