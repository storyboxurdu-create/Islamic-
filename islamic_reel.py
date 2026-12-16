import os
import re
import subprocess
from urllib.parse import quote
import requests
from PIL import Image

QUERIES = ["money", "family", "mistake", "sleep", "football", "mosque"]
OUT_DIR = os.path.abspath("media_test_out")
os.makedirs(OUT_DIR, exist_ok=True)


def clean_str(raw: str) -> str:
    return "".join(
        ch for ch in (raw or "") if ord(ch) < 128 and not ch.isspace()
    )


def try_video(q: str, key: str, out_mp4: str) -> str:
    if not key:
        return "NO_KEY"
    url = (
        "https://pixabay.com/api/videos/?key="
        + key
        + "&q="
        + quote(q)
        + "&safesearch=true&per_page=3"
    )
    try:
        r = requests.get(url, timeout=12)
        r.raise_for_status()
        hits = r.json().get("hits", [])
        for h in hits:
            vids = h.get("videos", {})
            vurl = (
                (vids.get("tiny") or {}).get("url")
                or (vids.get("small") or {}).get("url")
            )
            if vurl:
                vr = requests.get(clean_str(vurl), timeout=15)
                vr.raise_for_status()
                if len(vr.content) > 10000:
                    with open(out_mp4, "wb") as f:
                        f.write(vr.content)
                    return f"OK_VIDEO ({len(vr.content)}B)"
        return f"ZERO_HITS_OR_SMALL (hits={len(hits)})"
    except Exception as e:
        return f"ERR: {repr(e)}"


def try_photo(q: str, out_jpg: str) -> str:
    headers = {
        "User-Agent": (
            "IslamicQuizBot/1.0 (https://example.com; contact@example.com) "
            "Mozilla/5.0"
        )
    }
    url = (
        "https://commons.wikimedia.org/w/api.php?action=query&format=json"
        "&generator=search&gsrnamespace=6&gsrlimit=6&prop=imageinfo"
        "&iiprop=url&iiurlwidth=400&gsrsearch=" + quote(q)
    )
    try:
        r = requests.get(url, headers=headers, timeout=12)
        r.raise_for_status()
        pages = (r.json().get("query") or {}).get("pages") or {}
        for _, pdata in pages.items():
            for info in (pdata.get("imageinfo") or []):
                img_u = clean_str(info.get("thumburl") or info.get("url") or "")
                if not img_u.startswith(("http://", "https://")):
                    continue
                ir = requests.get(img_u, headers=headers, timeout=12)
                ir.raise_for_status()
                if len(ir.content) > 2500:
                    with open(out_jpg, "wb") as f:
                        f.write(ir.content)
                    with Image.open(out_jpg) as im:
                        im.verify()
                    return f"OK_PHOTO ({len(ir.content)}B)"
        return f"ZERO_PAGES (pages={len(pages)})"
    except Exception as e:
        return f"ERR: {repr(e)}"


def main():
    key = clean_str(os.environ.get("PIXABAY_API_KEY", ""))
    print(f"PIXABAY_API_KEY len={len(key)}")
    for q in QUERIES:
        mp4_p = os.path.join(OUT_DIR, f"{q}.mp4")
        jpg_p = os.path.join(OUT_DIR, f"{q}.jpg")
        v_res = try_video(q, key, mp4_p)
        p_res = try_photo(q, jpg_p)
        print(f"[{q}] video -> {v_res} | photo -> {p_res}")


if __name__ == "__main__":
    main()
