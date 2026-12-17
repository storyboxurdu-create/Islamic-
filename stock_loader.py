import glob
import json
import os
import re
import time
import requests

STOCK_DIR = os.path.abspath("question_stock")
SEEN_FILE = os.path.abspath("stock_seen.json")
API_ROOT = "https://" + "generativelanguage.googleapis.com/v1beta"


def _clean_key(raw: str) -> str:
    return "".join(ch for ch in (raw or "") if ord(ch) < 128 and not ch.isspace())


def _norm(text: str) -> str:
    return " ".join((text or "").split()).strip()


def _load_seen() -> set[str]:
    seen = set()
    if os.path.exists(SEEN_FILE):
        try:
            with open(SEEN_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                seen.update(_norm(x) for x in data if _norm(x))
        except Exception as e:
            print("Seen read err:", repr(e))

    for p in sorted(glob.glob(os.path.join(STOCK_DIR, "*.json"))):
        try:
            with open(p, "r", encoding="utf-8") as f:
                items = json.load(f)
            if isinstance(items, list):
                for it in items:
                    if isinstance(it, dict) and it.get("question"):
                        seen.add(_norm(str(it["question"])))
        except Exception as e:
            print("Scan err:", os.path.basename(p), repr(e))
    return seen


def _save_seen(seen: set[str]) -> None:
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(sorted(seen), f, ensure_ascii=False, indent=2)


def _next_batch_path() -> str:
    os.makedirs(STOCK_DIR, exist_ok=True)
    existing = sorted(glob.glob(os.path.join(STOCK_DIR, "success_batch_*.json")))
    nums = []
    for p in existing:
        m = re.search(r"success_batch_(\d+)\.json$", os.path.basename(p))
        if m:
            nums.append(int(m.group(1)))
    nxt = (max(nums) + 1) if nums else 1
    return os.path.join(STOCK_DIR, f"success_batch_{nxt:04d}.json")


def _is_good_text_model(name: str) -> bool:
    low = name.lower()
    if "gemini" not in low:
        return False
    bad_words = ("tts", "audio", "image", "embedding", "veo", "imagen", "live", "aqa")
    return not any(b in low for b in bad_words)


def _candidate_models(api_key: str) -> list[str]:
    found: list[str] = []
    try:
        r = requests.get(f"{API_ROOT}/models", params={"key": api_key}, timeout=20)
        r.raise_for_status()
        for m in r.json().get("models", []):
            name = str(m.get("name", "")).replace("models/", "").strip()
            methods = m.get("supportedGenerationMethods", []) or []
            if name and _is_good_text_model(name) and ("generateContent" in methods or not methods):
                found.append(name)
    except Exception as e:
        print("ListModels err:", repr(e))

    preferred = [
        "gemini-flash-lite-latest",
        "gemini-flash-latest",
        "gemini-2.0-flash",
        "gemini-2.5-flash",
        "gemini-1.5-flash",
    ]
    ordered = [m for m in preferred if m in found] + [m for m in found if m not in preferred]
    for fb in preferred:
        if fb not in ordered:
            ordered.append(fb)
    return ordered[:6]


def _extract_json_list(txt: str) -> list[dict]:
    s = (txt or "").strip()
    if s.startswith("```"):
        s = re.sub(r"^```(?:json)?\s*|\s*```$", "", s, flags=re.S).strip()
    try:
        parsed = json.loads(s)
        if isinstance(parsed, list):
            return parsed
        if isinstance(parsed, dict):
            for v in parsed.values():
                if isinstance(v, list):
                    return v
    except Exception:
        pass
    m = re.search(r"\[[\s\S]*\]", s)
    if m:
        chunk = m.group(0)
        try:
            parsed = json.loads(chunk)
            if isinstance(parsed, list):
                return parsed
        except Exception:
            last_brace = chunk.rfind("}")
            if last_brace != -1:
                try:
                    parsed = json.loads(chunk[: last_brace + 1] + "]")
                    if isinstance(parsed, list):
                        return parsed
                except Exception:
                    pass
    return []


def _parse_three_options(raw_opts) -> list[list[str]] | None:
    letters = ["A", "B", "C"]
    entries = []
    if isinstance(raw_opts, dict):
        for k in ["A", "B", "C", "a", "b", "c", "0", "1", "2"]:
            if k in raw_opts:
                entries.append((k, raw_opts[k]))
    elif isinstance(raw_opts, list):
        for idx, item in enumerate(raw_opts[:3]):
            entries.append((letters[idx], item))
    else:
        return None

    if len(entries) != 3:
        return None

    parsed_opts: list[list[str]] = []
    for oi, (key_lbl, val) in enumerate(entries):
        b_lbl = f"{letters[oi]})"
        en_scene = ""
        ur_lbl = ""
        if isinstance(val, (list, tuple)):
            if len(val) >= 3:
                en_scene = str(val[1]).strip()
                ur_lbl = str(val[2]).strip()
            elif len(val) == 2:
                ur_lbl = str(val[0]).strip()
                en_scene = str(val[1]).strip()
            elif len(val) == 1:
                ur_lbl = str(val[0]).strip()
        elif isinstance(val, dict):
            ur_lbl = str(val.get("urdu") or val.get("ur") or val.get("label") or val.get("text") or "").strip()
            en_scene = str(val.get("scene") or val.get("english") or val.get("en") or "").strip()
        elif isinstance(val, str):
            ur_lbl = val.strip()

        if not ur_lbl and en_scene:
            ur_lbl = en_scene
        if not en_scene and ur_lbl:
            en_scene = ur_lbl
        if not ur_lbl:
            return None
        parsed_opts.append([b_lbl, en_scene, ur_lbl])

    return parsed_opts


def _call_gemini_batch(count: int, avoid_sample: list[str]) -> list[dict]:
    api_key = _clean_key(os.environ.get("GEMINI_API_KEY", ""))
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is missing")

    avoid_txt = "\n".join(f"- {q}" for q in avoid_sample[-40:])
    prompt = (
        f"Generate {count} unique short quiz questions in Urdu about worldly success "
        "(discipline, hard work, skills, habits, time management, money wisdom, focus, patience) for a YouTube Short.\n"
        "Rules:\n"
        "- Question: max 2 short lines in simple natural Urdu.\n"
        "- Each of the 3 options (A, B, C): [\"A)\", \"2-3 word visual English scene\", \"1-3 Urdu words\"].\n"
        "- correct_index must be 0, 1, or 2.\n"
        "- Keep answer_label, question_speech, and answer_speech concise in Urdu.\n"
        f"Do not repeat these questions:\n{avoid_txt}\n"
        "Return ONLY a valid JSON list without markdown."
    )

    for model_name in _candidate_models(api_key):
        for attempt in range(2):
            try:
                r = requests.post(
                    f"{API_ROOT}/models/{model_name}:generateContent",
                    params={"key": api_key},
                    json={
                        "contents": [{"parts": [{"text": prompt}]}],
                        "generationConfig": {"maxOutputTokens": 4096, "temperature": 0.7},
                    },
                    timeout=90,
                )
                if r.status_code in (429, 503):
                    print(f"Gemini status {r.status_code} on {model_name}, waiting...")
                    time.sleep(4)
                    continue
                r.raise_for_status()
                txt = r.json()["candidates"][0]["content"]["parts"][0]["text"]
                data = _extract_json_list(txt)
                if data:
                    print("Using model:", model_name, "raw_count:", len(data))
                    return data
                print("Empty/unparsed list from:", model_name, "preview:", repr(txt[:180]))
                break
            except Exception as e:
                print("Gemini batch err:", model_name, repr(e))
                time.sleep(2)
    return []


def generate_batch(batch_size: int = 25) -> int:
    seen = _load_seen()
    raw_items = _call_gemini_batch(batch_size, list(seen))
    valid_new: list[dict] = []

    for idx, it in enumerate(raw_items, start=1):
        if not isinstance(it, dict):
            print(f"Skip item {idx}: not dict")
            continue
        q_raw = it.get("question") or it.get("q")
        if not q_raw:
            print(f"Skip item {idx}: missing question")
            continue
        q_str = str(q_raw).strip()
        qn = _norm(q_str)
        if not qn or qn in seen:
            print(f"Skip item {idx}: duplicate/empty question")
            continue
        opts = _parse_three_options(it.get("options"))
        if not opts:
            print(f"Skip item {idx}: invalid options -> {repr(it.get('options'))[:120]}")
            continue

        ans_lbl = str(it.get("answer_label", "")).strip() or f"درست جواب: {opts[int(it.get('correct_index', 0)) % 3][2]}"
        valid_new.append({
            "id": str(it.get("id") or f"q_{len(seen) + idx:06d}"),
            "question": q_str,
            "options": opts,
            "correct_index": int(it.get("correct_index", 0)) % 3,
            "answer_label": ans_lbl,
            "question_speech": str(it.get("question_speech", "")).strip() or q_str.replace("\n", " "),
            "answer_speech": str(it.get("answer_speech", "")).strip() or ans_lbl,
        })
        seen.add(qn)

    if not valid_new:
        print("No new valid questions generated in this pass.")
        return 0

    out_path = _next_batch_path()
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(valid_new, f, ensure_ascii=False, indent=2)
    _save_seen(seen)
    print(f"Saved {len(valid_new)} questions -> {out_path} (total unique seen: {len(seen)})")
    return len(valid_new)


if __name__ == "__main__":
    target_batches = int(os.environ.get("STOCK_BATCHES_PER_RUN", "1"))
    per_batch = int(os.environ.get("STOCK_BATCH_SIZE", "25"))
    total_added = 0
    for _ in range(max(1, target_batches)):
        total_added += generate_batch(batch_size=per_batch)
    print(f"Done. Added {total_added} new questions.")
