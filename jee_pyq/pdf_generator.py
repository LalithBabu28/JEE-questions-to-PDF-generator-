from __future__ import annotations

import html
import re
from pathlib import Path

from playwright.async_api import async_playwright


# ============================================================
# TITLE
# ============================================================

def slug_title(url: str) -> str:
    slug = url.rstrip("/").split("/")[-1]
    return re.sub(r"[-_]+", " ", slug).title()


SECTION_ORDER = [
    "MCQ (Single Correct Answer)",
    "MCQ (More than One Correct Answer)",
    "Numerical",
    "Unknown",
]

LETTER_FALLBACK = "ABCDEFGH"


# ============================================================
# BUILD HTML
# ============================================================

def build_html(title: str, questions: list[dict]) -> str:
    sections: dict[str, list[dict]] = {}
    for q in questions:
        section = q.get("section") or "Unknown"
        sections.setdefault(section, []).append(q)

    ordered_sections = [s for s in SECTION_ORDER if sections.get(s)]
    for s in sections:
        if s not in ordered_sections:
            ordered_sections.append(s)

    parts: list[str] = []

    # ========================================================
    # COVER PAGE
    # ========================================================
    total = len(questions)
    counts_html = "".join(
        f'<div class="cover-count-row">'
        f'<span>{html.escape(section)}</span>'
        f'<span>{len(sections[section])}</span>'
        f"</div>"
        for section in ordered_sections
    )

    parts.append(
        f"""
        <div class="cover">
            <div class="cover-kicker">JEE MAIN &middot; PREVIOUS YEAR QUESTIONS</div>
            <h1>{html.escape(title)}</h1>
            <div class="cover-total">{total} Questions</div>
            <div class="cover-counts">{counts_html}</div>
        </div>
        """
    )

    # ========================================================
    # QUESTIONS, BY SECTION
    # ========================================================
    for section in ordered_sections:
        qs = sections[section]

        parts.append(
            f"""
            <div class="section">
                <h2 class="section-title">{html.escape(section)}
                    <span class="section-count">{len(qs)} Questions</span>
                </h2>
            """
        )

        for index, q in enumerate(qs, start=1):
            exam = q.get("exam", "") or ""
            year = q.get("year", "") or ""
            date_shift = q.get("date_shift", "") or ""
            marks_pos = q.get("marks_positive", "")
            marks_neg = q.get("marks_negative", "")

            exam_year = " ".join(v for v in [exam, year] if v)

            marks_html = ""
            if marks_pos or marks_neg:
                marks_html = (
                    '<span class="marks">'
                    + (f'<span class="mark-pos">{html.escape(marks_pos)}</span>' if marks_pos else "")
                    + (f'<span class="mark-neg">{html.escape(marks_neg)}</span>' if marks_neg else "")
                    + "</span>"
                )

            question_html = q.get("question_html", "")

            options = q.get("options") or []
            options_html = ""
            if options:
                items = []
                for i, opt in enumerate(options):
                    letter = opt.get("letter") or LETTER_FALLBACK[i % len(LETTER_FALLBACK)]
                    items.append(
                        f"""
                        <div class="option">
                            <span class="option-letter">{html.escape(letter)}</span>
                            <div class="option-content">{opt.get("html", "")}</div>
                        </div>
                        """
                    )
                options_html = f'<div class="options">{"".join(items)}</div>'

            parts.append(
                f"""
                <div class="question">
                    <div class="question-meta">
                        <span class="qnum">Q{index}.</span>
                        <span class="meta-exam">{html.escape(exam_year)}</span>
                        <span class="meta-shift">{html.escape(date_shift)}</span>
                        {marks_html}
                    </div>
                    <div class="question-content">{question_html}</div>
                    {options_html}
                </div>
                """
            )

        parts.append("</div>")

    return f"""
<!DOCTYPE html>
<html>
<head>
<meta charset="UTF-8">
<title>{html.escape(title)}</title>
<style>

@page {{
    size: A4;
    margin: 20mm 16mm 18mm 16mm;
}}

* {{ box-sizing: border-box; }}

html, body {{ margin: 0; padding: 0; }}

body {{
    font-family: "Segoe UI", Arial, Helvetica, sans-serif;
    font-size: 11pt;
    line-height: 1.55;
    color: #1a1a1a;
    background: white;
}}

/* Accessibility-only duplicate of every equation: must stay
   invisible or MathJax equations render twice / garbled. */
mjx-assistive-mml {{
    display: none !important;
}}

/* ============================================================
   COVER
   ============================================================ */

.cover {{
    min-height: 240mm;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    text-align: center;
    page-break-after: always;
    break-after: page;
}}

.cover-kicker {{
    letter-spacing: 2px;
    font-size: 10pt;
    font-weight: 700;
    color: #1d4ed8;
    margin-bottom: 6mm;
}}

.cover h1 {{
    margin: 0 0 8mm;
    font-size: 26pt;
    font-weight: 700;
    max-width: 160mm;
}}

.cover-total {{
    font-size: 13pt;
    color: #444;
    margin-bottom: 10mm;
}}

.cover-counts {{
    border-top: 1px solid #ddd;
    padding-top: 6mm;
    width: 120mm;
}}

.cover-count-row {{
    display: flex;
    justify-content: space-between;
    font-size: 10.5pt;
    padding: 2mm 0;
    border-bottom: 1px dotted #ddd;
}}

.cover-count-row span:last-child {{
    font-weight: 700;
    color: #1d4ed8;
}}

/* ============================================================
   SECTION
   ============================================================ */

.section {{ margin-bottom: 6mm; }}

.section + .section {{
    page-break-before: always;
    break-before: page;
}}

.section-title {{
    font-size: 15pt;
    font-weight: 700;
    margin: 0 0 8mm;
    padding-bottom: 3mm;
    border-bottom: 2px solid #1a1a1a;
    display: flex;
    align-items: baseline;
    justify-content: space-between;
}}

.section-count {{
    font-size: 9.5pt;
    font-weight: 500;
    color: #777;
}}

/* ============================================================
   QUESTION
   ============================================================ */

.question {{
    break-inside: avoid;
    page-break-inside: avoid;
    margin-bottom: 8mm;
    padding-bottom: 6mm;
    border-bottom: 1px solid #e5e5e5;
}}

.question-meta {{
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 3mm;
    margin-bottom: 3mm;
    font-size: 9.5pt;
}}

.qnum {{
    font-size: 12.5pt;
    font-weight: 700;
    color: #1a1a1a;
    margin-right: 1mm;
}}

.meta-exam {{
    font-weight: 600;
    color: #333;
}}

.meta-shift {{
    color: #666;
}}

.marks {{
    margin-left: auto;
    display: flex;
    gap: 2mm;
}}

.mark-pos, .mark-neg {{
    font-size: 8.5pt;
    font-weight: 700;
    padding: 0.5mm 2mm;
    border-radius: 3px;
}}

.mark-pos {{ background: #e6f4ea; color: #1e7e34; }}
.mark-neg {{ background: #fdecea; color: #c62828; }}

/* ============================================================
   QUESTION / OPTION CONTENT
   ============================================================ */

.question-content {{ width: 100%; margin-bottom: 4mm; }}

.question-content p, .option-content p {{ margin: 2mm 0; }}
.question-content p:first-child, .option-content p:first-child {{ margin-top: 0; }}

.question-content img, .option-content img {{
    display: block;
    max-width: 90%;
    max-height: 95mm;
    width: auto;
    height: auto;
    margin: 4mm auto;
    object-fit: contain;
}}

.question-content table, .option-content table {{
    border-collapse: collapse;
    max-width: 100%;
    margin: 4mm auto;
}}

.question-content td, .question-content th,
.option-content td, .option-content th {{
    padding: 1.5mm 3mm;
    border: 1px solid #ccc;
}}

mjx-container {{
    max-width: 100%;
    overflow-x: auto;
}}

a {{ color: inherit; text-decoration: none; }}

/* ============================================================
   OPTIONS
   ============================================================ */

.options {{
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 3mm 6mm;
    margin-top: 3mm;
}}

.options:has(.option-content img) {{
    grid-template-columns: 1fr;
}}

.option {{
    display: flex;
    align-items: flex-start;
    gap: 2.5mm;
    break-inside: avoid;
}}

.option-letter {{
    flex: 0 0 auto;
    width: 6mm;
    height: 6mm;
    border-radius: 50%;
    background: #eef2ff;
    color: #1d4ed8;
    font-weight: 700;
    font-size: 9pt;
    display: flex;
    align-items: center;
    justify-content: center;
}}

.option-content {{
    flex: 1 1 auto;
    min-width: 0;
}}

.option-content img {{ margin: 1mm 0; max-height: 40mm; }}

</style>
</head>
<body>
{''.join(parts)}
</body>
</html>
"""


# ============================================================
# GENERATE PDF
# ============================================================

async def make_pdf(title: str, questions: list[dict], output: Path) -> None:
    print()
    print("=" * 70)
    print("STARTING PDF GENERATION")
    print("=" * 70)

    output.parent.mkdir(parents=True, exist_ok=True)

    html_text = build_html(title, questions)
    print(f"Questions received by PDF generator: {len(questions)}")

    html_file = output.with_suffix(".html")
    html_file.write_text(html_text, encoding="utf-8")
    print(f"HTML created: {html_file}")

    async with async_playwright() as p:
        print("Starting browser...")
        try:
            browser = await p.chromium.launch(channel="chrome", headless=True)
        except Exception:
            browser = await p.chromium.launch(headless=True)
        print("Browser started successfully.")

        page = await browser.new_page(viewport={"width": 1280, "height": 1000})

        print("Loading generated HTML...")
        await page.set_content(html_text, wait_until="load")
        print("HTML loaded.")

        await page.wait_for_timeout(1000)

        image_count = await page.locator("img").count()
        print(f"Images found in PDF: {image_count}")

        # Wait for every image to finish loading (or fail) before printing,
        # otherwise Chrome prints blank boxes for slow-loading images.
        await page.evaluate(
            """
            async () => {
                const images = Array.from(document.images);
                await Promise.all(images.map(image => {
                    if (image.complete) return Promise.resolve();
                    return new Promise(resolve => {
                        image.addEventListener("load", resolve, { once: true });
                        image.addEventListener("error", resolve, { once: true });
                    });
                }));
            }
            """
        )

        print("Creating PDF...")
        try:
            await page.pdf(
                path=str(output),
                format="A4",
                print_background=True,
                display_header_footer=True,
                header_template="<div></div>",
                footer_template=(
                    '<div style="width:100%;font-size:8pt;color:#888;'
                    'text-align:center;padding-top:2mm;">'
                    '<span class="pageNumber"></span> / <span class="totalPages"></span>'
                    "</div>"
                ),
                margin={"top": "20mm", "right": "16mm", "bottom": "18mm", "left": "16mm"},
            )
        except Exception as error:
            print("\nPDF GENERATION ERROR")
            print(repr(error))
            await browser.close()
            raise

        await browser.close()

    print()
    print("=" * 70)
    print("PDF CREATED SUCCESSFULLY")
    print("=" * 70)
    print(f"PDF: {output}")
