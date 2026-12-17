import glob
import json
import os

STOCK_DIR = os.path.abspath("question_stock")
USED_FILE = os.path.abspath("used_questions.json")


def _normalize_q(text: str) -> str:
    return " ".join((text or "").split()).strip()


def load_used_questions() -> set[str]:
    if not os.path.exists(USED_FILE):
        return set()
    try:
        with open(USED_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            return {_normalize_q(x) for x in data if _normalize_q(x)}
    except Exception as e:
        print("Used list read err:", repr(e))
    return set()


def mark_questions_used(questions: list[str]) -> None:
    used = load_used_questions()
    for q in questions:
        nq = _normalize_q(q)
        if nq:
            used.add(nq)
    with open(USED_FILE, "w", encoding="utf-8") as f:
        json.dump(sorted(used), f, ensure_ascii=False, indent=2)


def pick_unused_stock_questions(limit: int = 2) -> list[dict]:
    if not os.path.isdir(STOCK_DIR):
        return []
    used = load_used_questions()
    picked: list[dict] = []

    for path in sorted(glob.glob(os.path.join(STOCK_DIR, "*.json"))):
        try:
            with open(path, "r", encoding="utf-8") as f:
                items = json.load(f)
            if not isinstance(items, list):
                continue
            for it in items:
                if not isinstance(it, dict) or not it.get("question"):
                    continue
                q_text = str(it["question"])
                if _normalize_q(q_text) in used:
                    continue
                raw_opts = it.get("options", [])[:3]
                if len(raw_opts) != 3:
                    continue
                opts = []
                for idx_o, o in enumerate(raw_opts):
                    b_lbl = str(o[0]) if len(o) > 0 else f"{['A', 'B', 'C'][idx_o]})"
                    en_q = str(o[1]).strip() if len(o) > 1 else ""
                    ur_lbl = str(o[2]).strip() if len(o) > 2 else str(o[1]).strip()
                    opts.append((b_lbl, en_q, ur_lbl))
                al = str(it.get("answer_label", ""))
                picked.append({
                    "question": q_text,
                    "options": opts,
                    "correct_index": int(it.get("correct_index", 0)) % 3,
                    "answer_label": al,
                    "question_speech": str(it.get("question_speech", q_text)),
                    "answer_speech": str(it.get("answer_speech", al)),
                })
                if len(picked) >= limit:
                    return picked
        except Exception as e:
            print("Stock file err:", os.path.basename(path), repr(e))

    return picked
