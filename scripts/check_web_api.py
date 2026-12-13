"""Smoke-test the CCE 2.0 web API against a running server.

Usage:
    python scripts/check_web_api.py
    $env:WEB_BASE="http://127.0.0.1:8077"; python scripts/check_web_api.py

Checks every paper's summary, question payload (no answer keys), section counts,
numbering and server-side scoring, then prints any problems found.
"""
import json, os, sys, urllib.request
sys.path.insert(0, ".")
from web.main import questions_col

BASE = os.environ.get("WEB_BASE", "http://127.0.0.1:8000").rstrip("/")

def get(path):
    req = urllib.request.Request(BASE + path, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=90) as r:
        return r.status, r.read()

def post(path, payload):
    req = urllib.request.Request(BASE + path, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json", "Accept": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=90) as r:
        return r.status, json.loads(r.read())

problems = []
status, body = get("/api/papers")
papers = json.loads(body)["papers"]
print("summaries:", len(papers))
for summary in papers:
    n = summary["paper"]
    if sum(s["question_count"] for s in summary["sections"]) != 150:
        problems.append((n, "summary question counts"))
    if sum(s["marks"] for s in summary["sections"]) != 150:
        problems.append((n, "summary marks"))
    status, body = get(f"/api/papers/{n}")
    paper = json.loads(body)
    qs = [q for s in paper["sections"] for q in s["questions"]]
    if len(qs) != 150:
        problems.append((n, f"{len(qs)} questions"))
    if len({q["question_id"] for q in qs}) != len(qs):
        problems.append((n, "duplicate ids"))
    if sorted(q["number"] for q in qs) != list(range(1, 151)):
        problems.append((n, "numbering"))
    for q in qs:
        leaked = [k for k in q if k.startswith("answer")]
        if leaked:
            problems.append((n, f"leaked {leaked}"))
            break
    for section in paper["sections"]:
        expected = next(s for s in summary["sections"] if s["name"] == section["name"])["question_count"]
        if len(section["questions"]) != expected:
            problems.append((n, f"section {section['name']} count"))

    docs = list(questions_col().find({"paper": n}))
    scored = [q for q in docs if q.get("status") == "active" and isinstance(q.get("answer_index"), int)]
    answers = {q["question_id"]: q["answer_index"] for q in scored}
    answers["bogus-question-id"] = 2
    status, result = post(f"/api/papers/{n}/submit", {"answers": answers, "marked": [], "elapsed_seconds": 10})
    r = result["result"]
    if r["total"] != len(scored):
        problems.append((n, f"total {r['total']} != {len(scored)}"))
    if r["correct"] != len(scored):
        problems.append((n, f"correct {r['correct']} != {len(scored)}"))
    if r["wrong"] != 0 or r["unattempted"] != 0:
        problems.append((n, f"wrong/unattempted {r['wrong']}/{r['unattempted']}"))
    if len(result["review"]) != len(docs):
        problems.append((n, f"review {len(result['review'])} != {len(docs)}"))

print("problems:", len(problems))
for p in problems[:20]:
    print(p)
