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
    r = requests.get(url, headers=headers, timeout=timeout, allow_redirects=True)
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
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
        )
    }
    r = requests.get(url, headers=headers, timeout=timeout, allow_redirects=True)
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


def _fetch_unsplash_real_photo(short_q: str, out_path: str) -> bool:
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
        )
    }
    try:
        search_url = f"[https://unsplash.com/s/photos/](https://unsplash.com/s/photos/){quote(short_q.replace(' ', '-'))}"
        r = requests.get(search_url, headers=headers, timeout=12)
        r.raise_for_status()
        matches = re.findall(
            r"https://images\.unsplash\.com/photo-[A-Za-z0-9\-]+(?:\?[^\"'\s<>]+)?",
            r.text,
        )
        for m in matches:
            clean_u = m.replace("&amp;", "&")
            if "auto=format" not in clean_u:
                sep = "&" if "?" in clean_u else "?"
                clean_u = f"{clean_u}{sep}auto=format&fit=crop&w=400&q=80"
            if _download_valid_img(clean_u, out_path):
                return True
    except Exception as e:
        print("Unsplash backup error:", short_q, e)
    return False


def build_rounded_mask_png(w: int, h: int, radius: int, out_png: str) -> str:
    mask = Image.new("L", (w, h), 0)
    mdraw = ImageDraw.Draw(mask)
    mdraw.rounded_rectangle([0, 0, w, h], radius=radius, fill=255)
    mask.save(out_png)
    return out_png


def prepare_option_clip(
    query: str,
    clip_path: str,
    work_dir: str,
    tag: str,
    w: int = 204,
    h: int = 160,
    clip_dur: float = 4.0,
) -> str | None:
    api_key = os.environ.get("PIXABAY_API_KEY", "").strip()
    cleaned_q = re.sub(r"[^A-Za-z\s]+", " ", query or "").strip()
    words = [w_item for w_item in cleaned_q.split() if len(w_item) >= 2]
    short_q = " ".join(words[:2])
    if not short_q:
        return None

    raw_mp4 = os.path.join(work_dir, f"{tag}_raw.mp4")
    got_video = False

    if api_key:
        try:
            v_url = (
                f"[https://pixabay.com/api/videos/?key=](https://pixabay.com/api/videos/?key=){api_key}"
                f"&q={quote(short_q)}&safesearch=true&per_page=5"
            )
            r = requests.get(v_url, timeout=12)
            r.raise_for_status()
            hits = r.json().get("hits", [])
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
            print("Pixabay video skip:", short_q, e)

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
            print("Video frame extract error:", short_q, e)

    # Real photo fallback turned into subtle motion frames
    photo_jpg = os.path.join(work_dir, f"{tag}_photo.jpg")
    got_photo = False
    if api_key:
        try:
            p_url = (
                f"[https://pixabay.com/api/?key=](https://pixabay.com/api/?key=){api_key}"
                f"&q={quote(short_q)}&image_type=photo&safesearch=true&per_page=6"
            )
            r = requests.get(p_url, timeout=10)
            r.raise_for_status()
            hits = r.json().get("hits", [])
            for hit in hits:
                img_url = hit.get("webformatURL") or hit.get("largeImageURL")
                if img_url and _download_valid_img(img_url, photo_jpg):
                    got_photo = True
                    break
        except Exception as e:
            print("Pixabay photo skip:", short_q, e)

    if not got_photo:
        got_photo = _fetch_unsplash_real_photo(short_q, photo_jpg)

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
