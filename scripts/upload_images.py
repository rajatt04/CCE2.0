#!/usr/bin/env python3
"""
Upload every image referenced by the extracted JSON papers to Cloudinary and
rewrite the JSON files so that image fields contain Cloudinary URLs instead
of local paths.

Credentials are read from environment variables (never stored in code):
    CLOUDINARY_CLOUD_NAME
    CLOUDINARY_API_KEY
    CLOUDINARY_API_SECRET

Usage (PowerShell):
    $env:CLOUDINARY_CLOUD_NAME='...'
    $env:CLOUDINARY_API_KEY='...'
    $env:CLOUDINARY_API_SECRET='...'
    python scripts/upload_images.py

Options:
    --workers N    parallel uploads (default 6)
    --force        re-upload images that already have a saved URL
    --dry-run      only report how many images would be uploaded

The local path -> URL mapping is saved to data/cloudinary_urls.json, so a
re-run can resume/skip already uploaded images.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import cloudinary
import cloudinary.uploader

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
MAPPING_FILE = DATA / "cloudinary_urls.json"
IMAGE_PREFIX = "data/images/"


def load_papers() -> list[Path]:
    return sorted(
        DATA.glob("paper_*.json"),
        key=lambda p: int(p.stem.split("_")[1]),
    )


def collect_image_paths(papers: list[Path]) -> list[str]:
    """Unique local image paths in stable order."""
    seen: set[str] = set()
    paths: list[str] = []
    for paper_path in papers:
        paper = json.loads(paper_path.read_text(encoding="utf-8"))
        for section in paper["sections"]:
            for question in section["questions"]:
                candidates = (
                    list(question["question_images"])
                    + [p for group in question["option_images"] for p in group]
                    + list(question["question_images_gu"])
                    + [p for group in question["option_images_gu"] for p in group]
                )
                for path in candidates:
                    if path not in seen:
                        seen.add(path)
                        paths.append(path)
    return paths


def public_id_for(local_path: str) -> str:
    """data/images/paper_1/q67_opt_A_1.png -> cce2/paper_1/q67_opt_A_1"""
    relative = local_path[len(IMAGE_PREFIX):]
    return "cce2/" + relative.rsplit(".", 1)[0]


def upload_one(local_path: str) -> tuple[str, str]:
    """Upload a single image with retries; returns (local_path, secure_url)."""
    source = ROOT / local_path
    public_id = public_id_for(local_path)
    last_error: Exception | None = None

    for attempt in range(6):
        try:
            result = cloudinary.uploader.upload(
                str(source),
                public_id=public_id,
                overwrite=True,
                resource_type="image",
            )
            return local_path, result["secure_url"]
        except Exception as error:  # network / rate limit / API error
            last_error = error
            if attempt < 5:
                time.sleep(2 ** attempt)
    raise RuntimeError(f"{local_path}: {last_error}")


def rewrite_paper(paper: dict, mapping: dict[str, str]) -> int:
    """Replace local image paths with URLs in-place; returns replacements."""
    replaced = 0

    def swap(path: str) -> str:
        nonlocal replaced
        url = mapping.get(path)
        if url is None:
            return path
        replaced += 1
        return url

    for section in paper["sections"]:
        for question in section["questions"]:
            question["question_images"] = [swap(p) for p in question["question_images"]]
            question["question_images_gu"] = [swap(p) for p in question["question_images_gu"]]
            question["option_images"] = [
                [swap(p) for p in group] for group in question["option_images"]
            ]
            question["option_images_gu"] = [
                [swap(p) for p in group] for group in question["option_images_gu"]
            ]
    return replaced


def validate_urls(papers: list[Path]) -> list[str]:
    """Ensure no local image path remains in any JSON.",
    """
    problems: list[str] = []
    for paper_path in papers:
        paper = json.loads(paper_path.read_text(encoding="utf-8"))
        for section in paper["sections"]:
            for question in section["questions"]:
                local = (
                    [p for p in question["question_images"] if p.startswith(IMAGE_PREFIX)]
                    + [p for group in question["option_images"] for p in group if p.startswith(IMAGE_PREFIX)]
                    + [p for p in question["question_images_gu"] if p.startswith(IMAGE_PREFIX)]
                    + [p for group in question["option_images_gu"] for p in group if p.startswith(IMAGE_PREFIX)]
                )
                if local:
                    problems.append(f"{paper_path.name} Q{question['number']}: {len(local)} local path(s)")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description="Upload paper images to Cloudinary.")
    parser.add_argument("--workers", type=int, default=6, help="parallel uploads (default 6)")
    parser.add_argument("--force", action="store_true", help="re-upload already mapped images")
    parser.add_argument("--dry-run", action="store_true", help="only report work to do")
    args = parser.parse_args()

    cloud_name = os.environ.get("CLOUDINARY_CLOUD_NAME")
    api_key = os.environ.get("CLOUDINARY_API_KEY")
    api_secret = os.environ.get("CLOUDINARY_API_SECRET")
    if not (cloud_name and api_key and api_secret):
        print("ERROR: set CLOUDINARY_CLOUD_NAME, CLOUDINARY_API_KEY and CLOUDINARY_API_SECRET")
        return 1
    cloudinary.config(
        cloud_name=cloud_name,
        api_key=api_key,
        api_secret=api_secret,
        secure=True,
    )

    papers = load_papers()
    if not papers:
        print("ERROR: no data/paper_*.json files found")
        return 1

    mapping: dict[str, str] = {}
    if MAPPING_FILE.exists():
        mapping = json.loads(MAPPING_FILE.read_text(encoding="utf-8"))

    all_paths = collect_image_paths(papers)
    pending = [p for p in all_paths if args.force or p not in mapping]
    print(f"papers: {len(papers)} | images: {len(all_paths)} | "
          f"already mapped: {len(all_paths) - len(pending)} | to upload: {len(pending)}")

    if args.dry_run:
        return 0

    errors: list[str] = []
    completed = 0
    if pending:
        with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
            futures = {pool.submit(upload_one, path): path for path in pending}
            for future in as_completed(futures):
                completed += 1
                try:
                    local_path, url = future.result()
                    mapping[local_path] = url
                except Exception as error:
                    errors.append(str(error))
                if completed % 50 == 0 or completed == len(pending):
                    print(f"  uploaded {completed}/{len(pending)} (errors: {len(errors)})")

    MAPPING_FILE.write_text(
        json.dumps(dict(sorted(mapping.items())), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    if errors:
        print(f"\nUPLOAD FAILED: {len(errors)} error(s). JSON not modified.")
        for error in errors[:20]:
            print("  -", error)
        return 2

    replaced_total = 0
    for paper_path in papers:
        paper = json.loads(paper_path.read_text(encoding="utf-8"))
        replaced = rewrite_paper(paper, mapping)
        paper_path.write_text(
            json.dumps(paper, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        replaced_total += replaced

    problems = validate_urls(papers)
    print(f"\nJSON updated: {replaced_total} image path(s) replaced with URLs.")
    if problems:
        print(f"VALIDATION: {len(problems)} paper(s) still contain local paths:")
        for problem in problems[:20]:
            print("  -", problem)
        return 3

    print("VALIDATION: OK - no local image paths remain.")
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
