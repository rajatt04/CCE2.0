"""Parse monthly current-affairs Markdown notes stored in the data folder.

The same parser powers the CA Latest notes page and the MCQ generator, so a
new monthly file only has to be dropped into ``data/`` once.
"""

from __future__ import annotations

import html
import re
from pathlib import Path
from typing import Any, Iterator

MONTH_NAMES = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)
MONTH_NUMBERS = {name.lower(): number for number, name in enumerate(MONTH_NAMES, start=1)}
MONTH_LABELS = {number: name for number, name in enumerate(MONTH_NAMES, start=1)}

CA_SECTION = "CA Latest"
CA_PAPER = "CA"

_BULLET_RE = re.compile(r"^[*•\-]\s+(.*)$")
_NUMBER_RE = re.compile(r"^\d+\.\s+(.*)$")
_SEPARATOR_RE = re.compile(r"^:?-{3,}:?$")
_MONTH_HEADING_RE = re.compile(
    r"^\s*#{0,1}\s*([A-Za-z]+)\s+(\d{4})(?::|\s|$)", re.I
)
_TOPIC_H2_RE = re.compile(r"^\s*##\s+(.+?)\s*$")
_TOPIC_PLAIN_RE = re.compile(r"^\s*\d+\.\s+([A-Za-z][^:]{2,90})\s*$")
_NOISE_RE = re.compile(
    r"use code with caution|followup|would you like me to|upload pages|extract a consolidated",
    re.I,
)


def slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug or "notes"


def inline_markdown(text: str) -> str:
    """Escape raw HTML, then render the small Markdown subset used in notes."""
    value = html.escape(text.strip())
    value = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", value)
    value = re.sub(r"(?<!\*)\*([^*\n]+?)\*(?!\*)", r"<em>\1</em>", value)
    value = re.sub(r"`([^`]+)`", r"<code>\1</code>", value)
    return value


def render_markdown(lines: list[str]) -> tuple[str, int]:
    """Render bullets, sub-bullets, headings and tables from one topic."""
    parts: list[str] = []
    paragraph: list[str] = []
    list_tag: str | None = None
    note_count = 0
    index = 0

    def flush_paragraph() -> None:
        nonlocal paragraph
        if paragraph:
            parts.append(f"<p>{inline_markdown(' '.join(paragraph))}</p>")
            paragraph = []

    def close_list() -> None:
        nonlocal list_tag
        if list_tag:
            parts.append(f"</{list_tag}>")
            list_tag = None

    while index < len(lines):
        raw = lines[index].rstrip()
        stripped = raw.strip()
        if not stripped or stripped == "---" or _NOISE_RE.search(stripped):
            flush_paragraph()
            close_list()
            index += 1
            continue
        if stripped.startswith("|"):
            flush_paragraph()
            close_list()
            rows: list[list[str]] = []
            while index < len(lines) and lines[index].strip().startswith("|"):
                rows.append(
                    [cell.strip() for cell in lines[index].strip().strip("|").split("|")]
                )
                index += 1
            header = rows[0]
            divider = rows[1] if len(rows) > 1 else []
            has_divider = bool(divider) and all(
                _SEPARATOR_RE.fullmatch(cell.replace(" ", "")) for cell in divider
            )
            body_rows = rows[2:] if has_divider else rows[1:]
            head_html = "".join(f"<th>{inline_markdown(cell)}</th>" for cell in header)
            body_html = "".join(
                "<tr>" + "".join(f"<td>{inline_markdown(cell)}</td>" for cell in row) + "</tr>"
                for row in body_rows
            )
            parts.append(
                '<div class="ca-table-wrap"><table><thead><tr>'
                + head_html
                + "</tr></thead><tbody>"
                + body_html
                + "</tbody></table></div>"
            )
            continue
        bullet = _BULLET_RE.match(stripped)
        numbered = _NUMBER_RE.match(stripped)
        if bullet or numbered:
            note_count += 1
            flush_paragraph()
            tag = "ol" if numbered else "ul"
            content = (numbered or bullet).group(1)
            depth = min((len(raw) - len(raw.lstrip())) // 2, 2)
            if list_tag != tag:
                close_list()
                parts.append(f'<{tag} class="ca-list">')
                list_tag = tag
            depth_class = f' class="ca-depth-{depth}"' if depth else ""
            parts.append(f"<li{depth_class}>{inline_markdown(content)}</li>")
            index += 1
            continue
        if stripped.startswith("### "):
            flush_paragraph()
            close_list()
            parts.append(f'<h4 class="ca-subhead">{inline_markdown(stripped[4:])}</h4>')
            index += 1
            continue
        paragraph.append(stripped)
        index += 1
    flush_paragraph()
    close_list()
    return "".join(parts), note_count


def _split_months(text: str, filename: str) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None

    def flush() -> None:
        nonlocal current
        if current and current["lines"]:
            blocks.append(current)
        current = None

    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("<FollowUp"):
            break
        if _NOISE_RE.search(stripped):
            continue
        match = _MONTH_HEADING_RE.match(line)
        if match:
            month = MONTH_NUMBERS.get(match.group(1).lower())
            if not month:
                continue
            flush()
            year = int(match.group(2))
            current = {
                "label": f"{MONTH_LABELS[month]} {year}",
                "month": month,
                "year": year,
                "anchor": f"{MONTH_LABELS[month].lower()}-{year}",
                "source": filename,
                "lines": [],
            }
            continue
        if current is not None:
            current["lines"].append(line)
    flush()
    return blocks


def _split_sections(lines: list[str]) -> list[dict[str, Any]]:
    sections: list[dict[str, Any]] = []
    current_title = ""
    current_slug = ""
    body: list[str] = []

    def flush() -> None:
        nonlocal body, current_title, current_slug
        if not current_title:
            return
        rendered, count = render_markdown(body)
        if rendered:
            sections.append(
                {
                    "title": current_title,
                    "slug": current_slug,
                    "lines": list(body),
                    "html": rendered,
                    "note_count": count,
                }
            )
        body = []

    for line in lines:
        match = _TOPIC_H2_RE.match(line) or _TOPIC_PLAIN_RE.match(line)
        if match:
            flush()
            current_title = match.group(1).strip()
            current_slug = slugify(current_title)
            continue
        if current_title:
            body.append(line)
    flush()
    return sections


def load_ca_documents(data_dir: Path) -> list[dict[str, Any]]:
    """Read every monthly notes Markdown file and group it month-wise."""
    if not data_dir.is_dir():
        return []
    docs: list[dict[str, Any]] = []
    for path in sorted(data_dir.glob("*.md")):
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for block in _split_months(text, path.name):
            sections = _split_sections(block.pop("lines"))
            if not sections:
                continue
            block["sections"] = sections
            block["note_count"] = sum(section["note_count"] for section in sections)
            docs.append(block)
    docs.sort(key=lambda doc: (doc["year"], doc["month"]), reverse=True)
    return docs


def iter_notes(docs: list[dict[str, Any]]) -> Iterator[dict[str, str]]:
    """Yield each bullet-sized fact with its month and topic labels."""
    for doc in docs:
        for section in doc["sections"]:
            for line in section["lines"]:
                stripped = line.strip()
                if not stripped or stripped == "---" or _NOISE_RE.search(stripped):
                    continue
                match = _BULLET_RE.match(stripped) or _NUMBER_RE.match(stripped)
                if not match:
                    continue
                fact = match.group(1).strip()
                if len(fact) < 12:
                    continue
                yield {
                    "month": doc["label"],
                    "topic": section["title"],
                    "raw": fact,
                }
