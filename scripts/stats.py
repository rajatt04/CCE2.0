#!/usr/bin/env python3
"""Collect exact statistics for docs.md."""
import collections
import glob
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
files = sorted(ROOT.glob("data/paper_*.json"), key=lambda p: int(p.stem.split("_")[1]))

langs = collections.Counter()
letters = collections.Counter()
letters_gu = collections.Counter()
sections = collections.Counter()
status = collections.Counter()
mismatches, ignored = [], []
img_refs = 0
img_questions = 0
img_papers = set()
texts = collections.Counter()
total = 0

for f in files:
    p = json.loads(f.read_text(encoding="utf-8"))
    for s in p["sections"]:
        for q in s["questions"]:
            total += 1
            langs[tuple(q["languages"])] += 1
            sections[q["section"]] += 1
            status[q["status"]] += 1
            if q["answer_letter"]:
                letters[q["answer_letter"]] += 1
            if q["answer_letter_gu"]:
                letters_gu[q["answer_letter_gu"]] += 1
            if q["answer_mismatch"]:
                mismatches.append((p["paper"], q["number"], q["answer_letter"], q["answer_letter_gu"]))
            if q["status"] == "ignored":
                ignored.append((p["paper"], q["number"], q["section"]))
            imgs = (q["question_images"] + [x for g in q["option_images"] for x in g]
                    + q["question_images_gu"] + [x for g in q["option_images_gu"] for x in g])
            if imgs:
                img_questions += 1
                img_papers.add(p["paper"])
            img_refs += len(imgs)
            if q["question"]:
                key = q["question"].strip().lower()[:120]
                texts[key] += 1

dups = {k: v for k, v in texts.items() if v > 1}
json_size = sum(os.path.getsize(f) for f in files)
img_size = sum(os.path.getsize(x) for x in ROOT.glob("data/images/paper_*/*.png"))

print("total:", total)
print("languages:", dict(langs))
print("sections:", dict(sections))
print("status:", dict(status))
print("answer letters EN:", dict(letters))
print("answer letters GU:", dict(letters_gu))
print("mismatches:", len(mismatches), mismatches)
print("ignored:", len(ignored), ignored)
print("image refs:", img_refs, "| image questions:", img_questions, "| papers:", len(img_papers))
print("image files:", len(list(ROOT.glob('data/images/paper_*/*.png'))))
print("json total size MB: %.2f" % (json_size / 1048576))
print("images total size MB: %.2f" % (img_size / 1048576))
print("duplicate text groups:", len(dups), "| extra occurrences:", sum(v - 1 for v in dups.values()))
print("papers:", len(files))
print("syllabus size KB:", round(os.path.getsize(ROOT / 'Syllabus.pdf') / 1024))
