#!/usr/bin/env python3
"""
Extract a solved GSSSB CCE paper PDF into clean, bilingual JSON.

Source PDFs are bilingual: most questions appear twice under the same
Question Id - once in English and once in Gujarati. The English section
(Q1-14) and Gujarati section (Q16-30) appear only in their own language.
This script merges the language copies into one question object.

Correct answers are marked by text colour in the PDF:
    green (#008000) -> correct
    red   (#FF0000) -> incorrect

Some questions (mostly Quantitative Aptitude) render their stem and/or
options as images. Those images are cropped out of the PDF and saved under
data/images/paper_<N>/, then referenced from the JSON.

Usage:
    python scripts/extract_paper.py cce1_0_papers/P1.pdf
    python scripts/extract_paper.py cce1_0_papers/P1.pdf -o data/paper_1.json

Default output: <project_root>/data/paper_<N>.json
Requires: pymupdf  (pip install pymupdf)
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path

import pymupdf

# Sections in exam order, with their marks (1 mark per question).
SECTIONS: dict[str, int] = {
    "English": 15,
    "Gujarati": 15,
    "General Awareness and Current Affairs": 30,
    "Quantitative Aptitude": 30,
    "Reasoning": 60,
}

GREEN = 0x008000
SECTION_HEADER_MIN_SIZE = 15.0  # real headers are 18pt, body text is 12pt
IMAGE_DPI = 300

QUESTION_RE = re.compile(r"Question Number\s*:\s*(\d+)\s+Question Id\s*:\s*(\d+)")
OPTION_RE = re.compile(r"^(\d{10,})\.\s*(.*)$")
OPTION_NUMBER_RE = re.compile(r"^\d{10,}\.\s*$")
GUJARATI_RE = re.compile(r"[\u0A80-\u0AFF]")


def clean(text: str) -> str:
    """Normalise whitespace while keeping Gujarati / math text intact."""
    text = text.replace("\xa0", " ")
    return re.sub(r"\s+", " ", text).strip()


def has_gujarati(text: str) -> bool:
    return bool(GUJARATI_RE.search(text))


def is_answer_icon(bbox: tuple[float, float, float, float]) -> bool:
    """The small green/red check/cross icon next to each option number."""
    x0, y0, x1, y1 = bbox
    width, height = x1 - x0, y1 - y0
    return 10 <= width <= 14 and 10 <= height <= 14 and 125 <= x0 <= 140


def split_option_line(text: str) -> tuple[str, str] | None:
    """Return (option_id, inline_text) for a line like '4410098212216.  text'."""
    match = OPTION_RE.match(text)
    if not match:
        return None
    return match.group(1), clean(match.group(2))


def classify_images(images: list[dict], rows: list[tuple[int, float]]) -> tuple[list[dict], list[list[dict]]]:
    """Split images into stem images and per-option images using their position."""
    stem: list[dict] = []
    option_images: list[list[dict]] = [[] for _ in rows]

    for image in images:
        target: int | None = None
        if rows:
            first_page, first_y = rows[0]
            above_options = image["page"] < first_page or (
                image["page"] == first_page and image["ycenter"] < first_y - 1
            )
            if not above_options:
                same_page = [
                    (abs(image["ycenter"] - row_y), index)
                    for index, (row_page, row_y) in enumerate(rows)
                    if row_page == image["page"]
                ]
                if same_page:
                    _, target = min(same_page)
                else:
                    target = min(
                        range(len(rows)),
                        key=lambda i: abs(rows[i][1] - image["ycenter"]),
                    )

        if target is None:
            stem.append(image)
        else:
            option_images[target].append(image)

    return stem, option_images


def finalize_variant(variant: dict | None) -> None:
    """Clean a raw language copy and classify its images."""
    if variant is None:
        return
    variant["question"] = clean(" ".join(variant.pop("stem_parts")))
    language = "gu" if has_gujarati(
        variant["question"] + " " + " ".join(variant["options"])
    ) else "en"
    variant["language"] = language
    stem_images, option_images = classify_images(
        variant.pop("images"), variant.pop("option_rows")
    )
    variant["stem_images"] = stem_images
    variant["option_images"] = option_images


def parse_variants(doc: pymupdf.Document) -> list[dict]:
    """Parse every language copy of every question, in paper order."""
    variants: list[dict] = []
    current_section: str | None = None
    variant: dict | None = None

    for page_no, page in enumerate(doc):
        for block in page.get_text("dict")["blocks"]:
            if block["type"] == 1:  # image block
                bbox = tuple(block["bbox"])
                if variant is not None and not is_answer_icon(bbox):
                    variant["images"].append(
                        {
                            "page": page_no,
                            "bbox": bbox,
                            "ycenter": (bbox[1] + bbox[3]) / 2,
                        }
                    )
                continue

            for line in block["lines"]:
                spans = line["spans"]
                text = clean("".join(span["text"] for span in spans))
                if not text:
                    continue
                size = max((span["size"] for span in spans), default=0.0)
                line_bbox = tuple(line["bbox"])

                # Section header (large font), not an option whose text
                # happens to equal a section name.
                if size >= SECTION_HEADER_MIN_SIZE and text in SECTIONS:
                    current_section = text
                    continue

                # "Note: ... discrepancy ... question is ignored" banner.
                if size >= SECTION_HEADER_MIN_SIZE and (
                    text.startswith("Note:") or text.startswith("question is ignored")
                ):
                    if variant is not None:
                        variant["note"] = (variant["note"] + " " + text).strip()
                    continue

                header = QUESTION_RE.search(text)
                if header:
                    finalize_variant(variant)
                    variant = {
                        "number": int(header.group(1)),
                        "question_id": header.group(2),
                        "section": current_section,
                        "stem_parts": [],
                        "options": [],
                        "answer_index": None,
                        "note": "",
                        "images": [],
                        "option_rows": [],
                    }
                    variants.append(variant)
                    continue

                if variant is None:
                    continue
                if text == "Options :":
                    continue

                option = split_option_line(text)
                if option:
                    _, inline_text = option
                    variant["options"].append(inline_text)
                    variant["option_rows"].append(
                        (page_no, (line_bbox[1] + line_bbox[3]) / 2)
                    )
                    if any(
                        OPTION_NUMBER_RE.match(span["text"].strip())
                        and span["color"] == GREEN
                        for span in spans
                    ):
                        variant["answer_index"] = len(variant["options"]) - 1
                    continue

                # Continuation of the last option or of the question stem.
                if variant["options"]:
                    last = len(variant["options"]) - 1
                    variant["options"][last] = clean(
                        variant["options"][last] + " " + text
                    )
                else:
                    variant["stem_parts"].append(text)

    finalize_variant(variant)
    return variants


def save_images(
    doc: pymupdf.Document,
    image_dir: Path,
    image_rel_dir: Path,
    number: int,
    images: list[dict],
    suffix: str,
) -> list[str]:
    """Render image crops to PNG and return their paths relative to the project."""
    paths: list[str] = []
    for index, image in enumerate(images, start=1):
        image_dir.mkdir(parents=True, exist_ok=True)
        page = doc[image["page"]]
        pixmap = page.get_pixmap(
            clip=pymupdf.Rect(image["bbox"]), dpi=IMAGE_DPI, alpha=False
        )
        filename = f"q{number}{suffix}_{index}.png"
        pixmap.save(image_dir / filename)
        paths.append((image_rel_dir / filename).as_posix())
    return paths


def save_variant_images(
    doc: pymupdf.Document,
    image_dir: Path,
    image_rel_dir: Path,
    variant: dict,
    suffix: str,
) -> tuple[list[str], list[list[str]]]:
    number = variant["number"]
    question_images = save_images(
        doc,
        image_dir,
        image_rel_dir,
        number,
        variant["stem_images"],
        suffix + "_stem" if suffix else "_stem",
    )
    option_images: list[list[str]] = []
    for index, images in enumerate(variant["option_images"]):
        letter = chr(ord("A") + index)
        option_images.append(
            save_images(
                doc,
                image_dir,
                image_rel_dir,
                number,
                images,
                f"{suffix}_opt_{letter}" if suffix else f"_opt_{letter}",
            )
        )
    return question_images, option_images


def build_question(
    primary: dict,
    secondary: dict | None,
    primary_images: tuple[list[str], list[list[str]]],
    secondary_images: tuple[list[str], list[list[str]]] | None,
) -> dict:
    primary_stem_images, primary_option_images = primary_images
    secondary_stem_images, secondary_option_images = (
        secondary_images if secondary_images else ([], [])
    )

    ignored = bool(primary["note"]) or primary["answer_index"] is None
    if secondary is not None:
        ignored = ignored or bool(secondary["note"]) or secondary["answer_index"] is None

    answer_index = None if ignored else primary["answer_index"]
    answer_index_gu = None if (ignored or secondary is None) else secondary["answer_index"]
    answer_mismatch = (
        answer_index is not None
        and answer_index_gu is not None
        and answer_index != answer_index_gu
    )

    def answer_text(options: list[str], index: int | None) -> str | None:
        if index is None:
            return None
        text = options[index]
        return text if text else None

    languages = [primary["language"]]
    if secondary is not None:
        languages.append(secondary["language"])

    question = {
        "number": primary["number"],
        "question_id": primary["question_id"],
        "section": primary["section"],
        "languages": languages,
        "question": primary["question"],
        "question_gu": secondary["question"] if secondary else None,
        "question_images": primary_stem_images,
        "question_images_gu": secondary_stem_images if secondary else [],
        "options": primary["options"],
        "options_gu": secondary["options"] if secondary else None,
        "option_images": primary_option_images,
        "option_images_gu": secondary_option_images if secondary else [],
        "answer_index": answer_index,
        "answer_index_gu": answer_index_gu,
        "answer_letter": chr(ord("A") + answer_index) if answer_index is not None else None,
        "answer_letter_gu": chr(ord("A") + answer_index_gu) if answer_index_gu is not None else None,
        "answer_text": answer_text(primary["options"], answer_index),
        "answer_text_gu": answer_text(secondary["options"], answer_index_gu) if secondary else None,
        "answer_mismatch": answer_mismatch,
        "status": "ignored" if ignored else "active",
        "note": primary["note"] or (secondary["note"] if secondary else ""),
        "has_images": bool(primary_stem_images)
        or any(primary_option_images)
        or bool(secondary_stem_images)
        or any(secondary_option_images),
    }
    return question


def build_paper(pdf_path: Path, paper_number: int, project_root: Path) -> dict:
    doc = pymupdf.open(pdf_path)
    variants = parse_variants(doc)

    # Group the language copies of each question (same Question Id).
    groups: dict[str, list[dict]] = {}
    order: list[str] = []
    for variant in variants:
        if variant["question_id"] not in groups:
            groups[variant["question_id"]] = []
            order.append(variant["question_id"])
        groups[variant["question_id"]].append(variant)

    image_rel_dir = Path("data") / "images" / f"paper_{paper_number}"
    image_abs_dir = project_root / image_rel_dir
    if image_abs_dir.exists():
        shutil.rmtree(image_abs_dir)

    questions: list[dict] = []
    for question_id in order:
        copies = groups[question_id]
        english = next((v for v in copies if v["language"] == "en"), None)
        gujarati = next((v for v in copies if v["language"] == "gu"), None)

        if english is not None:
            primary, secondary = english, gujarati
        elif gujarati is not None:
            primary, secondary = gujarati, None
        else:  # pragma: no cover - every copy is classified in practice
            primary, secondary = copies[0], None

        primary_images = save_variant_images(
            doc, image_abs_dir, image_rel_dir, primary, ""
        )
        secondary_images = (
            save_variant_images(doc, image_abs_dir, image_rel_dir, secondary, "_gu")
            if secondary is not None
            else None
        )
        questions.append(
            build_question(primary, secondary, primary_images, secondary_images)
        )

    doc.close()
    questions.sort(key=lambda q: q["number"])

    sections = []
    for name, marks in SECTIONS.items():
        section_questions = [q for q in questions if q["section"] == name]
        sections.append(
            {
                "name": name,
                "marks": marks,
                "question_count": len(section_questions),
                "questions": section_questions,
            }
        )

    bilingual = sum(len(q["languages"]) == 2 for q in questions)
    return {
        "paper": paper_number,
        "source": pdf_path.as_posix(),
        "exam": "GSSSB Combined Competitive Examination (Class-III, Group A & B)",
        "tier": "Tier-1",
        "languages": ["en", "gu"],
        "total_questions": len(questions),
        "total_marks": sum(q["status"] == "active" for q in questions),
        "bilingual_questions": bilingual,
        "sections": sections,
    }


def validate(paper: dict) -> list[str]:
    """Return a list of problems; empty means the paper is clean."""
    problems: list[str] = []
    questions = [q for s in paper["sections"] for q in s["questions"]]

    if paper["total_questions"] != 150:
        problems.append(f"expected 150 questions, got {paper['total_questions']}")

    numbers = [q["number"] for q in questions]
    if numbers != list(range(1, 151)):
        problems.append("question numbers are not 1..150 in order")

    if len({q["question_id"] for q in questions}) != len(questions):
        problems.append("duplicate question ids found")

    for section in paper["sections"]:
        if section["question_count"] != section["marks"]:
            problems.append(
                f"{section['name']}: expected {section['marks']} "
                f"questions, got {section['question_count']}"
            )
        for q in section["questions"]:
            label = f"Q{q['number']}"
            if q["section"] != section["name"]:
                problems.append(f"{label}: wrong section tag")
            if len(q["options"]) != 4:
                problems.append(f"{label}: {len(q['options'])} options (expected 4)")
            if len(q["option_images"]) != len(q["options"]):
                problems.append(f"{label}: option_images not aligned")
            if not q["question"] and not q["question_images"]:
                problems.append(f"{label}: stem has no text or image")
            for index, option_text in enumerate(q["options"]):
                if not option_text and not q["option_images"][index]:
                    problems.append(f"{label}: option {index + 1} has no text or image")

            if q["question_gu"] is not None:
                if not q["question_gu"] and not q["question_images_gu"]:
                    problems.append(f"{label}: Gujarati stem has no text or image")
                if not q["options_gu"] or len(q["options_gu"]) != 4:
                    problems.append(f"{label}: Gujarati options not aligned")
                else:
                    if len(q["option_images_gu"]) != 4:
                        problems.append(f"{label}: Gujarati option_images not aligned")
                    for index, option_text in enumerate(q["options_gu"]):
                        if not option_text and not q["option_images_gu"][index]:
                            problems.append(
                                f"{label}: Gujarati option {index + 1} has no text or image"
                            )

            if q["status"] == "active":
                if q["answer_index"] is None:
                    problems.append(f"{label}: active but has no answer")
                elif not (0 <= q["answer_index"] <= 3):
                    problems.append(f"{label}: answer_index out of range")
                if q["question_gu"] is not None and q["answer_index_gu"] is None:
                    problems.append(f"{label}: Gujarati copy has no answer")
                if q["answer_index"] is not None and q["answer_index_gu"] is not None:
                    mismatch = q["answer_index"] != q["answer_index_gu"]
                    if mismatch != q["answer_mismatch"]:
                        problems.append(f"{label}: answer_mismatch flag is wrong")
            else:
                if any(
                    value is not None
                    for value in (
                        q["answer_index"],
                        q["answer_index_gu"],
                        q["answer_letter"],
                        q["answer_letter_gu"],
                        q["answer_text"],
                        q["answer_text_gu"],
                    )
                ):
                    problems.append(f"{label}: ignored but has answer data")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description="Extract a CCE paper PDF to JSON.")
    parser.add_argument("pdf", type=Path, help="path to the paper PDF, e.g. cce1_0_papers/P1.pdf")
    parser.add_argument("-o", "--output", type=Path, default=None, help="output JSON path")
    args = parser.parse_args()

    if not args.pdf.is_file():
        print(f"ERROR: PDF not found: {args.pdf}")
        return 1

    match = re.search(r"P(\d+)", args.pdf.stem, re.IGNORECASE)
    paper_number = int(match.group(1)) if match else 0

    root = Path(__file__).resolve().parent.parent
    output = args.output or root / "data" / f"paper_{paper_number}.json"
    output.parent.mkdir(parents=True, exist_ok=True)

    paper = build_paper(args.pdf, paper_number, root)
    problems = validate(paper)

    output.write_text(
        json.dumps(paper, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    questions = [q for s in paper["sections"] for q in s["questions"]]
    active = sum(q["status"] == "active" for q in questions)
    ignored = len(questions) - active
    with_images = sum(q["has_images"] for q in questions)
    mismatches = sum(q["answer_mismatch"] for q in questions)
    print(
        f"Paper {paper_number}: {paper['total_questions']} questions "
        f"({active} active, {ignored} ignored, {paper['bilingual_questions']} bilingual, "
        f"{with_images} with images, {mismatches} answer mismatches) -> {output}"
    )
    for section in paper["sections"]:
        print(f"  {section['name']:<40} {section['question_count']:>3}")
    if problems:
        print(f"\nVALIDATION: {len(problems)} problem(s):")
        for problem in problems:
            print(f"  - {problem}")
        return 2

    print("\nVALIDATION: OK")
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
