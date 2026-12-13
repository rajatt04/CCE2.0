#!/usr/bin/env python3
"""
Full integrity check of CCE data:
  1. local JSON files vs MongoDB documents  (field by field)
  2. internal consistency of every answer   (index <-> letter <-> text)
  3. structure: 150 questions, 1..150, 4 options per language, sections
  4. bilingual logic: languages list matches which fields are filled
  5. ignored / answer_mismatch flags
  6. every Cloudinary image URL is live (HTTP HEAD, parallel)
"""

import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import unquote, urlunsplit, urlsplit

import urllib.request
from pymongo import MongoClient

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"

# ---------- connection ----------
vals = {}
for line in (ROOT / "atlas-credentials.env").read_text(encoding="utf-8").splitlines():
    m = re.match(r"\s*([A-Za-z_]\w*)\s*=\s*(.*?)\s*$", line)
    if m:
        vals[m.group(1)] = m.group(2).strip().strip('"').strip("'")
sp = urlsplit(vals["MONGODB_URI"])
netloc = f"{urllib.request.quote(unquote(sp.username or ''))}:{urllib.request.quote(unquote(sp.password or ''))}@{sp.hostname}"
client = MongoClient(urlunsplit((sp.scheme, netloc, sp.path, sp.query, sp.fragment)),
                     serverSelectionTimeoutMS=20000)
db = client["cce2_0"]
papers_col, questions_col = db["papers"], db["questions"]

problems = []
def bad(msg):
    problems.append(msg)

# ---------- load local files ----------
files = sorted(DATA.glob("paper_*.json"), key=lambda p: int(p.stem.split("_")[1]))
print(f"local JSON files: {len(files)}")
if len(files) != 40:
    bad(f"expected 40 json files, found {len(files)}")

local = {}
for f in files:
    p = json.loads(f.read_text(encoding="utf-8"))
    local[p["paper"]] = p

# ---------- top level compare ----------
total_q = 0
for num, paper in sorted(local.items()):
    local_qs = [q for s in paper["sections"] for q in s["questions"]]
    total_q += len(local_qs)

    # structure
    if len(local_qs) != 150:
        bad(f"P{num}: local has {len(local_qs)} questions")
    if [q["number"] for q in local_qs] != list(range(1, 151)):
        bad(f"P{num}: local numbers not 1..150")
    if len({q["question_id"] for q in local_qs}) != 150:
        bad(f"P{num}: duplicate question_id in local")
    sec_counts = {s["name"]: s["question_count"] for s in paper["sections"]}
    expected = {"English": 15, "Gujarati": 15,
                "General Awareness and Current Affairs": 30,
                "Quantitative Aptitude": 30, "Reasoning": 60}
    if sec_counts != expected:
        bad(f"P{num}: section counts {sec_counts}")

    # mongo: papers summary
    summary = papers_col.find_one({"paper": num})
    if not summary:
        bad(f"P{num}: missing in papers collection")
    else:
        for key in ("total_questions", "total_marks", "bilingual_questions", "languages"):
            if summary.get(key) != paper.get(key):
                bad(f"P{num}: papers.{key} mismatch ({summary.get(key)} != {paper.get(key)})")

    # mongo: questions
    mongo_qs = list(questions_col.find({"paper": num}))
    if len(mongo_qs) != 150:
        bad(f"P{num}: mongo has {len(mongo_qs)} questions")
    by_id = {d["question_id"]: d for d in mongo_qs}
    for q in local_qs:
        d = by_id.get(q["question_id"])
        if not d:
            bad(f"P{num} Q{q['number']}: missing in mongo")
            continue
        for key, value in q.items():
            if d.get(key) != value:
                bad(f"P{num} Q{q['number']}: field '{key}' differs")
        if d.get("paper") != num:
            bad(f"P{num} Q{q['number']}: mongo paper field {d.get('paper')}")

print(f"local questions compared: {total_q}")

# ---------- answer / option consistency ----------
letters = "ABCD"
checked = 0
for num, paper in sorted(local.items()):
    for q in (q for s in paper["sections"] for q in s["questions"]):
        checked += 1
        label = f"P{num} Q{q['number']}"

        # options
        if len(q["options"]) != 4:
            bad(f"{label}: {len(q['options'])} EN options")
        if len(q["option_images"]) != 4:
            bad(f"{label}: option_images groups {len(q['option_images'])}")
        for i, (opt, imgs) in enumerate(zip(q["options"], q["option_images"])):
            if not opt and not imgs:
                bad(f"{label}: EN option {letters[i]} empty")
        if q["question_gu"] is not None:
            if len(q["options_gu"]) != 4:
                bad(f"{label}: {len(q['options_gu'])} GU options")
            if len(q["option_images_gu"]) != 4:
                bad(f"{label}: option_images_gu groups {len(q['option_images_gu'])}")
            for i, (opt, imgs) in enumerate(zip(q["options_gu"], q["option_images_gu"])):
                if not opt and not imgs:
                    bad(f"{label}: GU option {letters[i]} empty")

        # stem
        if not q["question"] and not q["question_images"]:
            bad(f"{label}: EN stem empty")
        if q["question_gu"] is not None and not q["question_gu"] and not q["question_images_gu"]:
            bad(f"{label}: GU stem empty")

        # answers
        if q["status"] == "active":
            ai = q["answer_index"]
            if ai is None or not (0 <= ai <= 3):
                bad(f"{label}: bad EN answer_index {ai}")
                continue
            if q["answer_letter"] != letters[ai]:
                bad(f"{label}: EN answer_letter != index")
            expected_text = q["options"][ai] or None  # image-only option -> None
            if q["answer_text"] != expected_text:
                bad(f"{label}: EN answer_text != options[index]")
            if q["answer_index_gu"] is not None:
                ag = q["answer_index_gu"]
                if not (0 <= ag <= 3):
                    bad(f"{label}: bad GU answer_index {ag}")
                if q["answer_letter_gu"] != letters[ag]:
                    bad(f"{label}: GU answer_letter != index")
                expected_gu = (q["options_gu"] or [""] * 4)[ag] or None
                if q["answer_text_gu"] != expected_gu:
                    bad(f"{label}: GU answer_text != options_gu[index]")
            elif q["question_gu"] is not None:
                bad(f"{label}: bilingual active but GU answer missing")
        else:
            if any(q[k] is not None for k in ("answer_index", "answer_index_gu",
                                               "answer_letter", "answer_letter_gu",
                                               "answer_text", "answer_text_gu")):
                bad(f"{label}: ignored but has answer data")

        # mismatch flag
        expected_mm = (q["answer_index"] is not None and q["answer_index_gu"] is not None
                       and q["answer_index"] != q["answer_index_gu"])
        if bool(q["answer_mismatch"]) != expected_mm:
            bad(f"{label}: answer_mismatch flag wrong")

        # languages list
        #   primary fields hold English for bilingual / English-only,
        #   but hold Gujarati for Gujarati-only questions (Q15, Q16-30).
        gu_script = re.compile(r"[\u0A80-\u0AFF]")
        if q["question_gu"] is not None:
            langs = ["en", "gu"]
        elif gu_script.search(q["question"]) or any(
            gu_script.search(o) for o in q["options"]
        ):
            langs = ["gu"]
        else:
            langs = ["en"]
        if q["languages"] != langs:
            bad(f"{label}: languages {q['languages']} vs derived {langs}")

print(f"answer/option checks:   {checked}")

# ---------- per-section totals in mongo ----------
sec_totals = {r["_id"]: r["n"] for r in questions_col.aggregate(
    [{"$group": {"_id": "$section", "n": {"$sum": 1}}}])}
expected_sec = {"English": 600, "Gujarati": 600,
                "General Awareness and Current Affairs": 1200,
                "Quantitative Aptitude": 1200, "Reasoning": 2400}
if sec_totals != expected_sec:
    bad(f"mongo section totals {sec_totals}")

# ---------- live image check ----------
urls = set()
for paper in local.values():
    for q in (q for s in paper["sections"] for q in s["questions"]):
        for field in ("question_images", "question_images_gu"):
            urls.update(q[field])
        for field in ("option_images", "option_images_gu"):
            for group in q[field]:
                urls.update(group)
print(f"unique image URLs:      {len(urls)}")

def head(url):
    try:
        req = urllib.request.Request(url, method="HEAD")
        with urllib.request.urlopen(req, timeout=30) as r:
            if r.status != 200:
                return url, f"HTTP {r.status}"
            ctype = r.headers.get("Content-Type", "")
            if not ctype.startswith("image/"):
                return url, f"content-type {ctype}"
            return url, None
    except Exception as e:
        return url, f"error {e}"

broken = []
with ThreadPoolExecutor(max_workers=12) as pool:
    for url, err in pool.map(head, sorted(urls)):
        if err:
            broken.append((url, err))
print(f"broken image URLs:      {len(broken)}")
for url, err in broken[:10]:
    bad(f"image {err}: {url}")

# ---------- summary ----------
print("\n" + "=" * 60)
if problems:
    print(f"PROBLEMS FOUND: {len(problems)}")
    for msg in problems[:50]:
        print("  -", msg)
    client.close()
    sys.exit(1)
print("ALL CHECKS PASSED - data is fully consistent")
client.close()
