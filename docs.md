# CCE 2.0 — Data Pipeline Documentation

**Project:** GSSSB Combined Competitive Examination (Class-III, Group A & B) — Tier-1 practice paper bank
**Last updated:** 13 December 2026
**Status:** Data extraction, cloud image hosting and MongoDB import **complete and verified**

---

## 1. What this project is

CCE 2.0 is a practice-paper platform for the GSSSB Combined Competitive Examination.
The first milestone was to convert the 40 official solved CCE 1.0 papers (PDF) into a
clean, bilingual (English + Gujarati), machine-readable question bank with answers and
images fully hosted in the cloud, and to load that bank into MongoDB so an app/website
can consume it.

### Source material

| File / folder | Description |
|---|---|
| `Syllabus.pdf` | Official syllabus + section weightage (Tier-1, 150 marks) |
| `cce1_0_papers/P1.pdf` … `P40.pdf` | 40 solved CCE 1.0 papers (150 questions each) |

### Exam structure (matches syllabus)

| Section | Questions | Marks |
|---|---|---|
| English | 15 | 15 |
| Gujarati | 15 | 15 |
| General Awareness and Current Affairs | 30 | 30 |
| Quantitative Aptitude | 30 | 30 |
| Reasoning | 60 | 60 |
| **Total** | **150** | **150** |

---

## 2. Current directory layout

```
CCE2.0/
├── docs.md                      ← this file
├── README.md                    ← quick start + website overview
├── requirements.txt             ← FastAPI/Uvicorn/Jinja2/PyMongo pins
├── .gitignore                   ← secrets / local data / PDFs excluded
├── Syllabus.pdf                 ← official syllabus
├── atlas-credentials.env        ← MongoDB Atlas credentials (do NOT commit)
├── cce1_0_papers/               ← source PDFs: P1.pdf … P40.pdf
├── web/                         ← website (FastAPI + Jinja + vanilla JS)
│   ├── main.py                  ← pages, paper API, server-side scoring
│   ├── templates/               ← base, home, papers, test, error
│   └── static/                  ← Material 3 CSS, JS, favicon
├── backup/
│   └── data/                    ← local backup (moved out of the live path)
│       ├── paper_1.json … paper_40.json   ← extracted question bank (bilingual)
│       ├── cloudinary_urls.json           ← local path → Cloudinary URL map (990)
│       └── images/
│           └── paper_1/ … paper_40/       ← local image crops (990 PNG)
└── scripts/
    ├── extract_paper.py         ← PDF → JSON (text, colours, bilingual, images)
    ├── upload_images.py         ← upload images to Cloudinary + rewrite JSON URLs
    ├── import_mongodb.py        ← JSON → MongoDB (cce2_0)
    ├── check_all_data.py        ← full JSON ↔ MongoDB integrity check
    ├── check_source_vs_json.py  ← re-parse PDFs and compare with JSON
    ├── check_web_api.py         ← smoke-test every website API endpoint
    ├── verify_mongodb.py        ← DB counts / indexes / URLs report
    ├── verify_images_mongo.py   ← image reference deep check
    ├── stats.py                 ← data statistics for documentation
    └── inspect_issues.py        ← ad-hoc debug helper
```

> 📦 **Local data is now kept in `backup/data/`** instead of the live `data/` path.
> MongoDB (`cce2_0`) and Cloudinary are the primary stores. The scripts use the
> live `data/` path, so restore the backup before re-running any import/upload job:
>
> ```powershell
> Move-Item backup\data data      # restore
> # ... run the scripts ...
> Move-Item data backup\data      # put it back
> ```

---

## 3. Extraction pipeline

### 3.1 `scripts/extract_paper.py`

Converts one solved PDF into a structured JSON file.

**How it works**

1. **Text layer** — reads the PDF with PyMuPDF (`pymupdf`). No OCR needed; all PDFs
   have a real text layer.
2. **Question boundaries** — detected by the header pattern
   `Question Number : N  Question Id : <id>`.
3. **Bilingual merge** — source PDFs contain most questions twice under the same
   Question Id: one English copy and one Gujarati copy. The script classifies each
   copy with a Gujarati Unicode regex (`\u0A80–\u0AFF`) and merges the pair into a
   single question object:
   - `question` / `options` → English
   - `question_gu` / `options_gu` → Gujarati
   - Gujarati-only questions (Q15 and Q16–30) use the Gujarati text as the primary
     fields, with `languages: ["gu"]`.
4. **Answer detection** — in the solved PDFs the correct option number is coloured
   **green `#008000`** and wrong ones **red `#FF0000`**. The script reads the span
   colour and records the 0-based answer index.
5. **Ignored questions** — the PDF prints a banner (`Note: … question is ignored`)
   for officially dropped questions. The note is captured and the question is marked
   `status: "ignored"` with all answer fields set to `null`.
6. **Image questions** — some Quantitative Aptitude stems/options are images. Image
   blocks are collected per question, classified as stem vs option images by their
   vertical position, cropped at **300 DPI** and saved to
   `data/images/paper_<N>/`.
7. **Validation** — the script validates 150 questions, numbering 1–150, 4 options,
   answer integrity and exits with code `2` on any problem.

### 3.2 Language layout per paper

| Questions | Languages |
|---|---|
| Q1–Q14 | English only |
| Q15 | Gujarati only (English→Gujarati translation question) |
| Q16–Q30 | Gujarati only |
| Q31–Q150 | English + Gujarati (bilingual) |

Each paper therefore has **120 bilingual questions**, **14 English-only** (Q1–Q14)
and **16 Gujarati-only** (Q15–Q30). Q15 sits in the English section but is an
English→Gujarati translation task, so its prompt is Gujarati-only in the source.

### 3.3 Run

```powershell
# one paper
python scripts/extract_paper.py cce1_0_papers/P1.pdf

# all 40 papers
1..40 | ForEach-Object { python scripts/extract_paper.py "cce1_0_papers/P$_.pdf" }
```

> ⚠️ Re-running the extractor rewrites image paths back to **local** paths.
> Re-run `scripts/upload_images.py` afterwards to restore Cloudinary URLs
> (already-uploaded images are skipped using `data/cloudinary_urls.json`).

---

## 4. JSON schema

### Paper document

```json
{
  "paper": 1,
  "source": "cce1_0_papers/P1.pdf",
  "exam": "GSSSB Combined Competitive Examination (Class-III, Group A & B)",
  "tier": "Tier-1",
  "languages": ["en", "gu"],
  "total_questions": 150,
  "total_marks": 150,
  "bilingual_questions": 120,
  "sections": [
    {
      "name": "English",
      "marks": 15,
      "question_count": 15,
      "questions": [ ... ]
    }
  ]
}
```

### Question document

```json
{
  "number": 67,
  "question_id": "4410092138048",
  "section": "Quantitative Aptitude",
  "languages": ["en", "gu"],

  "question": "English question text",
  "question_gu": "ગુજરાતી પ્રશ્ન",

  "question_images": ["https://res.cloudinary.com/.../q67_stem_1.png"],
  "question_images_gu": ["https://res.cloudinary.com/.../q67_gu_stem_1.png"],

  "options":    ["EN A", "EN B", "EN C", "EN D"],
  "options_gu": ["GU A", "GU B", "GU C", "GU D"],

  "option_images":    [[], [], [], []],
  "option_images_gu": [[], [], [], []],

  "answer_index": 1,
  "answer_index_gu": 1,
  "answer_letter": "B",
  "answer_letter_gu": "B",
  "answer_text": "EN correct option text",
  "answer_text_gu": "GU correct option text",

  "answer_mismatch": false,
  "status": "active",
  "note": "",
  "has_images": true
}
```

### Rules the app should follow

| `languages` | How to render |
|---|---|
| `["en"]` | Use `question`, `options`, `answer_*` |
| `["gu"]` | Primary fields already contain Gujarati (`question`, `options`, `answer_*`) |
| `["en", "gu"]` | English UI → primary fields; Gujarati UI → `*_gu` fields |

- Image-only stems/options have empty text and a Cloudinary URL in the matching
  `*_images` array.
- `answer_text` / `answer_text_gu` is `null` when the correct option is image-only.
- `status: "ignored"` → all answer fields are `null`; exclude from scoring.
- `answer_mismatch: true` → source PDF's English and Gujarati answer keys disagree
  (see §8); decide a policy in the app.

---

## 5. Data statistics (verified)

| Metric | Value |
|---|---|
| Papers | **40** |
| Total questions | **6,000** |
| Active questions | **5,990** |
| Ignored questions | **10** |
| Bilingual (EN + GU) | **4,800** |
| English-only | **560** (14 × 40) |
| Gujarati-only | **640** (16 × 40) |
| Questions with images | **162** |
| Papers with images | 39 (P30 has none) |
| Image references | **990** |
| Image files (local backup) | **990 PNG**, 1.08 MB |
| JSON total size | 11.39 MB |
| Duplicate question texts | 145 groups (1,051 extra occurrences) — source papers reuse questions |

### Section totals (all papers together)

| Section | Questions |
|---|---|
| English | 600 |
| Gujarati | 600 |
| General Awareness and Current Affairs | 1,200 |
| Quantitative Aptitude | 1,200 |
| Reasoning | 2,400 |

### Answer distribution (active questions)

| Letter | English key | Gujarati key |
|---|---|---|
| A | 1,909 | 1,492 |
| B | 1,531 | 1,168 |
| C | 1,443 | 1,197 |
| D | 1,107 | 935 |

---

## 6. Cloudinary image hosting

### 6.1 `scripts/upload_images.py`

- Collects every image path referenced by the 40 JSON files (990 unique).
- Uploads each PNG to Cloudinary under `cce2/paper_<N>/<filename>` with retries
  (exponential backoff, 6 attempts) and 6 parallel workers.
- Saves the `local path → secure_url` mapping to `data/cloudinary_urls.json`.
- Rewrites all four image fields in every JSON with the Cloudinary URLs.
- Idempotent: re-runs skip already-mapped images unless `--force` is passed.

### 6.2 Credentials

Read from environment variables (never hard-coded):

```powershell
$env:CLOUDINARY_CLOUD_NAME='...'
$env:CLOUDINARY_API_KEY='...'
$env:CLOUDINARY_API_SECRET='...'
python scripts/upload_images.py --workers 6
```

### 6.3 Result

| Item | Value |
|---|---|
| Cloud name | `evfjeslt` |
| Assets | 990 |
| Public ID pattern | `cce2/paper_<N>/<file stem>` |
| URL check | 990 / 990 → HTTP 200, `image/png` |
| Local paths remaining in JSON | 0 |

Example URL:
```
https://res.cloudinary.com/evfjeslt/image/upload/v1797130501/cce2/paper_1/q67_opt_A_1.png
```

> 🔐 The API secret was shared in chat during setup. **Rotate it** in the Cloudinary
> dashboard. Only environment variables are used by the scripts.

> 💡 Local images are kept in `backup/data/images/` as a backup and are not
> deleted by the upload script.

---

## 7. MongoDB import

### 7.1 Database

| Item | Value |
|---|---|
| Cluster | MongoDB Atlas (`ecgcsurat.3dpzzw2.mongodb.net`) |
| Database | **`cce2_0`** |
| Collections | `papers`, `questions` |

### 7.2 Documents

- **`papers`** — 40 documents, one summary per paper:
  paper number, exam, tier, languages, total/active/ignored question counts,
  answer-mismatch count, image count and section summaries.
- **`questions`** — 6,000 documents, one per question. The full question object is
  stored with an extra `paper` field.

### 7.3 Indexes

`questions`:

| Index | Type |
|---|---|
| `(paper, question_id)` | unique |
| `(paper, section, number)` | compound |
| `section` | single |
| `status` | single |

`papers`:

| Index | Type |
|---|---|
| `paper` | unique |

### 7.4 `scripts/import_mongodb.py`

- Reads `atlas-credentials.env` (or `MONGODB_URI` / `MONGODB_DB` env vars).
- Escapes special characters in the username/password (the password contains `@`).
- Upserts papers and questions by `(paper, question_id)` — **idempotent**.
- Deletes stale documents for questions/papers that no longer exist in the JSON.
- Prints a verification summary and exits non-zero on any mismatch.

```powershell
python scripts/import_mongodb.py
# optional: --db cce2_0
```

Sample query:

```python
from pymongo import MongoClient
db = MongoClient(uri)["cce2_0"]
db.questions.find_one({"paper": 1, "number": 1})
```

---

## 8. Verification performed

### 8.1 Internal consistency (JSON) — `scripts/check_all_data.py`

| Check | Result |
|---|---|
| Questions checked | 6,000 / 6,000 |
| Answer index ↔ letter ↔ text | ✅ |
| 4 options per language | ✅ |
| Empty stem/option | 0 |
| Languages field correctness | ✅ |
| Ignored / mismatch flags | ✅ |
| Image URLs live (HTTP HEAD) | 990 / 990 OK |
| **Problems** | **0** |

### 8.2 Source reconciliation — `scripts/check_source_vs_json.py`

All 40 PDFs were re-parsed and compared field-by-field with the stored JSON:

| Check | Result |
|---|---|
| Question text (EN + GU) | 6,000 / 6,000 match |
| Options (EN + GU) | 6,000 / 6,000 match |
| Answer index (from green colour) | 6,000 / 6,000 match |

### 8.3 MongoDB ↔ JSON — `scripts/check_all_data.py`

| Check | Result |
|---|---|
| Documents compared | 6,000 / 6,000 |
| Every field | identical |
| Paper summaries | 40 / 40 |
| Section totals | correct |
| **Problems** | **0** |

### 8.4 MongoDB reports

- `scripts/verify_mongodb.py` — counts, indexes, language sets, flags.
- `scripts/verify_images_mongo.py` — 162 image questions, 990 references,
  all Cloudinary, 990 unique.

---

## 9. Known source-level quirks (not extraction errors)

### 9.1 Five questions with conflicting answer keys in the PDF

The source PDFs mark a different option green in the English and Gujarati copy.
These are flagged with `"answer_mismatch": true`:

| Paper | Question | English | Gujarati |
|---|---|---|---|
| P6 | 131 | A | D |
| P6 | 132 | A | C |
| P12 | 134 | C | D |
| P18 | 129 | C | D |
| P39 | 129 | C | A |

All other 4,795 bilingual questions have identical answers in both languages.

**Policy needed:** keep flagged, score using the English key, or mark them ignored.

### 9.2 Ten officially ignored questions

The PDFs contain an "ignored question" note for these; they are stored with
`status: "ignored"` and no answer:

| Paper | Question | Section |
|---|---|---|
| P17 | 2 | English |
| P20 | 110 | Reasoning |
| P20 | 122 | Reasoning |
| P27 | 23 | Gujarati |
| P27 | 95 | Reasoning |
| P31 | 147 | Reasoning |
| P32 | 34 | General Awareness and Current Affairs |
| P39 | 118 | Reasoning |
| P39 | 147 | Reasoning |
| P40 | 133 | Reasoning |

### 9.3 Repeated questions across papers

145 question-text groups are repeated (1,051 extra occurrences). This is expected:
the official papers reuse questions across shifts. No action needed for storage;
the app may want to de-duplicate during random mock generation.

---

## 10. Reproduce everything from scratch

```powershell
# 0) if the local backup was moved, restore it first
Move-Item backup\data data

# 1) dependencies
python -m pip install pymupdf pymongo cloudinary

# 2) extract all papers (JSON + local image crops)
1..40 | ForEach-Object { python scripts/extract_paper.py "cce1_0_papers/P$_.pdf" }

# 3) upload images and rewrite JSON with Cloudinary URLs
$env:CLOUDINARY_CLOUD_NAME='...'
$env:CLOUDINARY_API_KEY='...'
$env:CLOUDINARY_API_SECRET='...'
python scripts/upload_images.py --workers 6

# 4) import into MongoDB (reads atlas-credentials.env)
python scripts/import_mongodb.py

# 5) verify
python scripts/check_all_data.py
python scripts/check_source_vs_json.py

# 6) put the local copy back in the backup folder
Move-Item data backup\data
```

Expected final line: `ALL CHECKS PASSED - data is fully consistent`.

---

## 11. Security notes

- `atlas-credentials.env` contains live Atlas credentials and **must not be
  committed** to version control.
- Cloudinary credentials are passed through environment variables only; they are
  not stored in any script or JSON file.
- The Cloudinary API secret shared during setup should be **rotated**.
- MongoDB Atlas access is currently open to the development IP; tighten the
  network access list before production.

---

## 12. Website

The website lives in `web/` and reads directly from MongoDB `cce2_0`.
Images are loaded from Cloudinary URLs stored in each question.

### 12.1 Stack

| Layer | Choice |
|---|---|
| Server | FastAPI + Uvicorn |
| Templates | Jinja2 (server-rendered shell) |
| Data | PyMongo → MongoDB Atlas |
| Styling | Hand-written Material 3 tokens + components |
| Icons | Material Symbols Rounded |
| Fonts | Nunito (headings) · Nunito Sans (body) · Noto Sans Gujarati |

### 12.2 Pages

| Route | Description |
|---|---|
| `/` | Landing page: blueprint, features, how it works, FAQ |
| `/papers` | Paper library with number search and “random paper” |
| `/paper/{n}` | Timed player: timer, palette, mark for review, result |
| `/error` | Styled 404/error page |

### 12.3 API

| Route | Notes |
|---|---|
| `GET /api/health` | Mongo ping |
| `GET /api/papers` | 40 paper summaries + `durationSeconds` |
| `GET /api/papers/{n}` | Sections + questions, **all answer fields removed** |
| `POST /api/papers/{n}/submit` | Scores answers server-side, returns review map |

Scoring rules:

- +1 for a correct answer, 0 for wrong or unattempted.
- Questions with `status: "ignored"` are never scored and appear as “Not scored”.
- The English `answer_index` is used for the 5 `answer_mismatch` questions
  (policy still open — see §9.1).
- `elapsed_seconds` is reported but does not affect scoring.

### 12.4 UI details

- Light/dark theme stored in `localStorage` (`cce.theme`).
- Question language toggle (`EN` / `ગુ`) stored in `cce.lang`; questions without a
  Gujarati copy fall back to the source text automatically.
- Keyboard shortcuts: `1`–`4` answer, `M` mark, `←`/`→` navigate.
- Timer auto-submits at zero; the palette is a bottom sheet below 1080 px.
- Answer review is grouped by section and rendered with `textContent` (no HTML
  injection from question data).

### 12.5 Run

```powershell
python -m pip install -r requirements.txt
python -m uvicorn web.main:app --reload
# http://127.0.0.1:8000
```

Environment: `MONGODB_URI` (or `atlas-credentials.env`), `MONGODB_DB` (default
`cce2_0`), `EXAM_DURATION_SECONDS` (default `7200`).

API smoke test (server must be running):

```powershell
$env:WEB_BASE="http://127.0.0.1:8000"; python scripts/check_web_api.py
```

It checks all 40 papers for correct section counts, 1–150 numbering, no leaked
answer fields and server-side scoring.

---

## 13. Next steps

1. Decide the policy for the 5 answer-mismatch questions (§9.1).
2. Generate the new **CCE 2.0 paper set** (fresh questions aligned to the syllabus)
   plus PDF export.
3. Topic/tagging pass for analytics and adaptive practice.
4. Optional website upgrades:
   - user accounts + saved attempt history (currently attempts are client-only)
   - section-wise practice mode and de-duplicated random mocks (§9.3)
   - explanations, bookmarks and performance trends
   - deploy behind HTTPS (e.g. Render/Fly) with Atlas IP allow-listing
