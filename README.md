# JEE PYQ Clean PDF Generator (fixed)

Takes an ExamSIDE JEE Main/Advanced chapter URL and produces a clean,
study-ready PDF of the questions and options.

## What changed in this fix

The old version dumped each question's raw site HTML (Tailwind CSS
classes, "Check Answer" buttons, language-switcher icon, etc.) straight
into the PDF after stripping all CSS — so nothing was styled and the
layout collapsed. It also had a duplicate-math bug and question
numbering that never worked.

This version parses every question card into clean structured data
(question text, options A/B/C/D, exam/year/shift, marks) in the browser,
then rebuilds a purpose-made print layout in `pdf_generator.py`:

- Fixed: duplicated / garbled equations (MathJax's hidden accessibility
  copy — `mjx-assistive-mml` — was being printed as visible text; it's
  now hidden).
- Fixed: question numbers were always blank (old regex looked for the
  literal word "Question" which never appears in the rendered text).
  Now uses continuous `Q1, Q2, ...` numbering per section.
- Fixed: layout — no more raw site markup / stray icons. Clean question
  card, colour-coded +4/-1 marks badge, a 2-column option grid that
  automatically becomes 1 column when the options are images (structural
  formulas etc.), a cover page with a per-type question count, and page
  numbers in the footer.
- Fixed: equations could get cut off because the page only waited a
  fixed 1 second before scraping. It now explicitly waits for MathJax to
  finish rendering every equation on the page.
- Added: each question URL is retried up to 2 times before being
  reported as a failure, instead of silently dropping it.
- Added: falls back to Playwright's bundled Chromium automatically if
  Google Chrome isn't installed on your machine.

## Install & run — unchanged from before

```bash
cd jee-pyq-generator
python -m venv .venv
.venv\Scripts\activate          # Windows
pip install -r requirements.txt
python -m playwright install chromium   # only needed if Chrome isn't already installed

python -m jee_pyq.main --url "https://questions.examside.com/past-years/jee/jee-main/chemistry/alcohols-phenols-and-ethers"
```

Output: `output/<Chapter_Name>_JEE_Main.pdf`

Useful flags (same as before): `--limit N` (test on N questions first),
`--workers N` (concurrency, 2–4 is polite), `--no-pdf` (just save
`data/questions.json`), `--headed` (watch the browser while it works).

## Note on this repo's automated fix

I could not run this scraper against questions.examside.com myself —
this project's own sandbox network is locked to a small allow-list
(pip/npm/github, no arbitrary websites), so it can't reach ExamSIDE or
its image CDN. Everything above was verified against the question data
already saved in `data/questions.json` from your last real run (real
site markup, real MathJax output), and a preview PDF was rendered from
that data to sanity-check the new layout. You'll need to run it once on
your machine, exactly as before, to generate a fresh PDF for a new URL.
