"""Generate a dedicated CA Latest MCQ bank from the monthly Markdown notes.

Run from the repo root:

    python scripts/generate_ca_questions.py            # write to MongoDB
    python scripts/generate_ca_questions.py --dry-run  # preview only

The insert is idempotent: questions are upserted by (paper, question_id).
"""

from __future__ import annotations

import argparse
import hashlib
import random
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from web.ca_notes import CA_PAPER, CA_SECTION, iter_notes, load_ca_documents  # noqa: E402
from web.main import questions_col  # noqa: E402

RNG = random.Random(2026)
LABEL_BOLD_RE = re.compile(r"^\*\*(.+?):\*\*\s*(.+)$")
LABEL_PLAIN_RE = re.compile(r"^([A-Za-z0-9][^:]{2,80}):\s+(.+)$")
NUMBER_RE = re.compile(r"\b\d+(?:[.,]\d+)?\b")
CAPITAL_RE = re.compile(r"\b[A-Z][A-Za-z.'\-]{2,}\b")
SECTION_WORDS = {
    "awards", "cabinet", "defense", "economy", "exercises", "important",
    "india", "international", "key", "military", "national", "news",
    "ranking", "rankings", "reports", "science", "schemes", "sports",
    "tech", "appointment", "appointments", "observances", "prizes",
}


def plain(text: str) -> str:
    value = str(text or "").replace("**", "").replace("`", "")
    value = re.sub(r"(?<!\w)\*(?!\w)", "", value)
    value = re.sub(r"\[\d+\]", "", value)
    return re.sub(r"\s+", " ", value).strip()


def shorten(text: str, limit: int = 140) -> str:
    value = plain(text)
    if len(value) <= limit:
        return value
    return value[:limit].rsplit(" ", 1)[0].rstrip(" ,;:-") + "…"


def kind(value: str) -> str:
    return "number" if NUMBER_RE.search(value) else "text"


def bold_candidates(raw: str) -> list[str]:
    out: list[str] = []
    for match in re.findall(r"\*\*(.+?)\*\*", raw):
        value = plain(match)
        if len(value) >= 2 and not value.endswith(":"):
            out.append(value)
    return out


def labelled_value(raw: str) -> tuple[str, str] | None:
    match = LABEL_BOLD_RE.match(raw) or LABEL_PLAIN_RE.match(raw)
    if not match:
        return None
    label = plain(match.group(1))
    value = plain(match.group(2))
    if len(label) < 3 or len(value) < 3:
        return None
    return label, value


def build_pools(facts: Iterable[dict[str, str]]):
    answers: list[dict[str, str]] = []
    pairs: list[dict[str, str]] = []
    for fact in facts:
        for candidate in bold_candidates(fact["raw"]):
            answers.append(
                {
                    "text": candidate,
                    "kind": kind(candidate),
                    "topic": fact["topic"],
                    "month": fact["month"],
                }
            )
        labelled = labelled_value(fact["raw"])
        if labelled:
            label, value = labelled
            pairs.append(
                {
                    "label": label,
                    "value": value,
                    "kind": kind(value),
                    "topic": fact["topic"],
                    "month": fact["month"],
                }
            )
    return answers, pairs


def choose(pool: list[dict[str, str]], answer: str, topic: str, month: str) -> list[str]:
    """Prefer distractors from the same topic, then the same month."""
    wanted_kind = kind(answer)
    normalised = answer.strip().lower()
    groups = (
        [x for x in pool if x["topic"] == topic and x["kind"] == wanted_kind],
        [x for x in pool if x["month"] == month and x["kind"] == wanted_kind],
        [x for x in pool if x["kind"] == wanted_kind],
    )
    chosen: list[str] = []
    for group in groups:
        for item in RNG.sample(group, len(group)):
            value = item.get("text") or item.get("value") or ""
            if value and value.strip().lower() != normalised and value not in chosen:
                chosen.append(value)
            if len(chosen) == 3:
                return chosen
    return chosen


def mutate_statement(raw: str, pool: list[dict[str, str]]) -> str | None:
    """Make a plausible false version of a plain statement."""
    statement = plain(raw)
    numbers = list(NUMBER_RE.finditer(statement))
    if numbers:
        match = RNG.choice(numbers)
        digits = re.sub(r"\D", "", match.group(0))
        if digits:
            original = int(digits)
            change = RNG.choice((1, 2, 3, 5, 10))
            replacement = str(original + change)
            return statement[: match.start()] + replacement + statement[match.end() :]
    names = [
        x["text"]
        for x in pool
        if x["kind"] == "text" and 4 <= len(x["text"]) <= 40
    ]
    name_set = {name.lower() for name in names}
    capitals = [
        match.group(0)
        for match in CAPITAL_RE.finditer(statement)
        if match.group(0).lower() not in SECTION_WORDS
        and match.group(0).lower() in name_set
    ]
    if names and capitals:
        target = RNG.choice(capitals)
        alternatives = [x for x in names if x.lower() != target.lower()]
        if alternatives:
            return statement.replace(target, RNG.choice(alternatives), 1)
    return None


def make_question(fact: dict[str, str], answers: list[dict[str, str]], pairs: list[dict[str, str]]):
    raw = fact["raw"]
    month = fact["month"]
    topic = fact["topic"]
    if plain(raw).rstrip().endswith(":") and len(plain(raw)) < 160:
        return None
    bold = bold_candidates(raw)
    if bold:
        answer = bold[0]
        statement = plain(raw.replace(f"**{answer}**", "_____", 1))
        if len(answer) < 2 or len(statement) < 20:
            return None
        question = f"Complete the statement from the {month} current-affairs notes: {statement}"
        distractors = choose(answers, answer, topic, month)
        kind_tag = "cloze"
    else:
        labelled = labelled_value(raw)
        if labelled:
            label, value = labelled
            answer = shorten(value, 110)
            question = (
                f"According to the {month} notes, what is the correct detail "
                f'for "{label}"?'
            )
            others = choose(pairs, value, topic, month)
            distractors = [shorten(other, 110) for other in others]
            kind_tag = "pair"
        else:
            statement = shorten(raw, 160)
            answer = statement
            question = f"Which statement about {topic} is correct as per the {month} notes?"
            distractors = []
            for _ in range(9):
                candidate = mutate_statement(raw, answers)
                if candidate and candidate != statement and candidate not in distractors:
                    distractors.append(shorten(candidate, 160))
                if len(distractors) == 3:
                    break
            kind_tag = "statement"
    if len(distractors) < 3:
        return None
    if len(set([answer, *distractors])) != 4:
        return None
    return {
        "question": question,
        "answer": answer,
        "distractors": distractors[:3],
        "month": month,
        "topic": topic,
        "kind": kind_tag,
    }


def to_document(item: dict[str, Any], number: int) -> dict[str, Any]:
    digest = hashlib.md5(item["question"].encode("utf-8")).hexdigest()
    qid = f"ca-{digest[:12]}"
    options = [*item["distractors"], item["answer"]]
    correct_at = int(digest, 16) % 4
    shift = (3 - correct_at) % 4
    options = options[shift:] + options[:shift]
    return {
        "number": number,
        "question_id": qid,
        "section": CA_SECTION,
        "paper": CA_PAPER,
        "languages": ["en"],
        "question": item["question"],
        "question_gu": None,
        "question_images": [],
        "question_images_gu": [],
        "options": options,
        "options_gu": None,
        "option_images": [[], [], [], []],
        "option_images_gu": [],
        "answer_index": correct_at,
        "answer_index_gu": None,
        "answer_letter": "ABCD"[correct_at],
        "answer_letter_gu": None,
        "answer_text": item["answer"],
        "answer_text_gu": None,
        "answer_mismatch": False,
        "status": "active",
        "note": f"{item['month']} · {item['topic']}",
        "has_images": False,
        "source": item["month"],
        "topic": item["topic"],
        "question_kind": item["kind"],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="print counts without writing")
    args = parser.parse_args()

    docs = load_ca_documents(ROOT / "data")
    facts = list(iter_notes(docs))
    answers, pairs = build_pools(facts)

    generated: list[dict[str, Any]] = []
    seen: set[str] = set()
    for fact in facts:
        item = make_question(fact, answers, pairs)
        if not item:
            continue
        digest = hashlib.md5(item["question"].encode("utf-8")).hexdigest()
        if digest in seen:
            continue
        seen.add(digest)
        generated.append(item)

    documents = [to_document(item, index) for index, item in enumerate(generated, start=1)]
    by_month = Counter(doc["source"] for doc in documents)
    by_kind = Counter(doc["question_kind"] for doc in documents)
    print(f"notes read  : {len(facts)}")
    print(f"MCQs made   : {len(documents)}")
    print(f"by month    : {dict(by_month)}")
    print(f"by type     : {dict(by_kind)}")
    print(f"answer mix  : {dict(Counter(doc['answer_letter'] for doc in documents))}")

    if args.dry_run:
        for doc in documents[:5]:
            print("\nQ:", doc["question"][:220])
            print("  ", " | ".join(doc["options"]))
            print("   answer:", doc["answer_letter"], doc["answer_text"])
        return

    col = questions_col()
    col.create_index([("paper", 1), ("question_id", 1)], unique=True)
    ids = [doc["question_id"] for doc in documents]
    for doc in documents:
        col.update_one(
            {"paper": CA_PAPER, "question_id": doc["question_id"]},
            {"$set": doc},
            upsert=True,
        )
    removed = col.delete_many({"paper": CA_PAPER, "question_id": {"$nin": ids}}).deleted_count
    print(f"inserted    : {len(documents)}")
    print(f"removed stale: {removed}")


if __name__ == "__main__":
    main()
