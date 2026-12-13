#!/usr/bin/env python3
"""Inspect the two reported problem classes: gu-only language derivation and
image-option answer_text."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
p = json.loads((ROOT / "data" / "paper_1.json").read_text(encoding="utf-8"))
qs = {q["number"]: q for s in p["sections"] for q in s["questions"]}

for n in (15, 30, 67, 89):
    q = qs[n]
    print(f"--- P1 Q{n} | section={q['section']} | languages={q['languages']}")
    print("  question   :", repr(q["question"][:70]))
    print("  question_gu:", repr(q["question_gu"]))
    print("  answer_index:", q["answer_index"], "answer_letter:", q["answer_letter"])
    print("  answer_text :", repr(q["answer_text"]))
    print("  options     :", [o[:40] for o in q["options"]])
    print("  option_imgs :", [len(g) for g in q["option_images"]])
