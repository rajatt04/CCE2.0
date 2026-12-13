# CCE 2.0

Bilingual practice platform for the **GSSSB Combined Competitive Examination, Class-III (Group A & B), Tier-1**.

40 solved papers · 6,000 questions · 4,800 bilingual · 990 diagram images · all served from **MongoDB Atlas** and **Cloudinary**.

## Features

- **Timed mock tests** — 2-hour countdown (configurable), question palette, mark-for-review, auto-submit.
- **Bilingual player** — switch any question between English and ગુજરાતી.
- **Section-wise analysis** — English, Gujarati, General Awareness, Quantitative Aptitude, Reasoning.
- **Answer review** — every question with your choice, the correct option and diagram images.
- **Material 3 UI** — brand palette (Padua, Bottle Green, Jewel), Nunito/Nunito Sans, Material Symbols Rounded, light/dark themes.
- **Server-side scoring** — answer keys never reach the browser before submission; ignored questions are excluded from scoring.

## Stack

| Layer | Technology |
|---|---|
| Backend | FastAPI + Uvicorn |
| Templates | Jinja2 |
| Database | MongoDB Atlas (`cce2_0`) |
| Images | Cloudinary |
| Frontend | Vanilla HTML/CSS/JS (no build step) |

## Quick start

```powershell
# 1) install dependencies
python -m pip install -r requirements.txt

# 2) credentials — create atlas-credentials.env with:
#    MONGODB_URI=mongodb+srv://<user>:<password>@<cluster>/...
#    MONGODB_DB=cce2_0

# 3) run
python -m uvicorn web.main:app --reload
```

Open <http://127.0.0.1:8000>.

| Variable | Default | Purpose |
|---|---|---|
| `MONGODB_URI` | from `atlas-credentials.env` | Atlas connection string |
| `MONGODB_DB` | `cce2_0` | Database name |
| `EXAM_DURATION_SECONDS` | `7200` | Test duration (2 hours) |

## Routes

| Route | Description |
|---|---|
| `/` | Landing page with blueprint, features and FAQ |
| `/papers` | Paper library (search + random paper) |
| `/paper/{number}` | Timed test player and result screen |
| `/api/papers` | Paper summaries + duration |
| `/api/papers/{number}` | Full paper, answer fields stripped |
| `/api/papers/{number}/submit` | Server-side scoring + per-question review |
| `/api/health` | MongoDB ping |

## Project layout

```
web/
├── main.py              FastAPI app, Mongo access, scoring API
├── templates/           base, home, papers, test, error
└── static/
    ├── css/app.css      Material 3 tokens + components
    ├── js/app.js        Theme toggle, snackbar
    ├── js/papers.js     Paper library
    ├── js/test.js       Test player, timer, palette, review
    └── favicon.svg
scripts/                 Extraction, upload, import and verification jobs
docs.md                  Data pipeline, schema, stats, verification, quirks
```

## Data

The live question bank is in **MongoDB** (`cce2_0.papers`, `cce2_0.questions`); images are on **Cloudinary**. A local copy is kept in `backup/data/` (git-ignored) as a fallback. See [docs.md](docs.md) for the extraction pipeline, schema, verification results and known source-level quirks.

> Never commit `atlas-credentials.env` or Cloudinary secrets. Rotate any credential that has been shared in plain text.
