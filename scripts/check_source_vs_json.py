#!/usr/bin/env python3
"""
Re-parse all 40 source PDFs (text + answer colours) and compare against the
stored JSON - question text, options, and answer index for both languages.

This does NOT write any images or JSON; it only reads the PDFs.
"""
import importlib.util
import json
import sys
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("extract_paper", ROOT / "scripts" / "extract_paper.py")
extract = importlib.util.module_from_spec(spec)
spec.loader.exec_module(extract)

problems = []
checked = 0

for number in range(1, 41):
    pdf = ROOT / "cce1_0_papers" / f"P{number}.pdf"
    doc = pymupdf.open(pdf)
    variants = extract.parse_variants(doc)
    doc.close()

    groups = {}
    for v in variants:
        groups.setdefault(v["question_id"], []).append(v)

    stored = json.loads((ROOT / "data" / f"paper_{number}.json").read_text(encoding="utf-8"))
    stored_qs = {q["question_id"]: q for s in stored["sections"] for q in s["questions"]}

    if set(groups) != set(stored_qs):
        problems.append(f"P{number}: question id set differs")
        continue

    for qid, copies in groups.items():
        checked += 1
        q = stored_qs[qid]
        en = next((v for v in copies if v["language"] == "en"), None)
        gu = next((v for v in copies if v["language"] == "gu"), None)
        primary, secondary = (en, gu) if en else (gu, None)

        label = f"P{number} Q{q['number']}"
        if primary["question"] != q["question"]:
            problems.append(f"{label}: question text differs")
        if primary["options"] != q["options"]:
            problems.append(f"{label}: EN options differ")
        if q["status"] == "active":
            if primary["answer_index"] != q["answer_index"]:
                problems.append(f"{label}: EN answer differs ({primary['answer_index']} vs {q['answer_index']})")
            if secondary is not None:
                if secondary["question"] != q["question_gu"]:
                    problems.append(f"{label}: GU question text differs")
                if secondary["options"] != q["options_gu"]:
                    problems.append(f"{label}: GU options differ")
                if secondary["answer_index"] != q["answer_index_gu"]:
                    problems.append(f"{label}: GU answer differs ({secondary['answer_index']} vs {q['answer_index_gu']})")

print(f"questions re-checked against PDFs: {checked}")
if problems:
    print(f"PROBLEMS: {len(problems)}")
    for p in problems[:40]:
        print("  -", p)
    sys.exit(1)
print("SOURCE RECONCILIATION: OK - every question, option and answer matches the PDF")
