from __future__ import annotations

import asyncio
import hashlib
import json
import re

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup
from playwright.async_api import (
    BrowserContext,
    Page,
    async_playwright,
)


# ============================================================
# QUESTION DATA MODEL
# ============================================================
#
# NOTE: This is a *structured* model (question text / options are
# kept separately), not a raw dump of the site's markup. That is
# what lets the PDF generator lay everything out cleanly instead
# of inheriting the site's own CSS classes (which are stripped and
# therefore useless once we leave the browser).

@dataclass
class Option:
    letter: str
    html: str


@dataclass
class Question:
    signature: str

    section: str          # = qtype, used for grouping in the PDF
    qtype: str
    page_number: str       # the number badge shown on the source page (not global)

    exam: str
    year: str
    date_shift: str
    marks_positive: str
    marks_negative: str

    question_html: str
    options: list[Option] = field(default_factory=list)

    source_url: str = ""


# ============================================================
# JAVASCRIPT USED TO FIND + EXTRACT QUESTION CARDS
# ============================================================
#
# Returns a *structured* object per card instead of an HTML blob,
# so the Python side never has to guess at markup meaning again.

EXTRACT_JS = r"""
() => {

    const norm = (value) => (value || "").replace(/\s+/g, " ").trim();

    // --------------------------------------------------------
    // Clean a cloned fragment: absolutize image URLs, strip
    // interactive / accessibility-duplicate / junk elements.
    // --------------------------------------------------------
    function cleanFragment(el) {
        if (!el) return el;

        el.querySelectorAll("img").forEach(img => {
            const src = img.getAttribute("src");
            if (src) {
                try {
                    img.setAttribute("src", new URL(src, document.baseURI).href);
                } catch (e) { /* ignore */ }
            }
            img.removeAttribute("loading");
            img.removeAttribute("data-orsrc");
            img.removeAttribute("srcset");
        });

        // mjx-assistive-mml is a visually-hidden accessibility
        // duplicate of the math (native <math> MathML). Some
        // browsers/print engines render <math> even without the
        // site's CSS, which produces a duplicated / garbled copy
        // of every equation. It must be removed for print.
        el.querySelectorAll(
            "button, input, textarea, script, style, noscript, " +
            "mjx-assistive-mml, " +
            '[aria-label*="Report" i], [title*="Report" i], ' +
            '[aria-label*="Share" i], [title*="Share" i], ' +
            '[aria-label*="Change Language" i], [alt*="Change Language" i]'
        ).forEach(node => node.remove());

        return el;
    }

    // --------------------------------------------------------
    // Find question cards. The site's real card wrapper class is
    // "question-component". Fall back to walking up from a
    // "Check Answer" button in case the markup changes.
    // --------------------------------------------------------
    let cards = [...document.querySelectorAll(".question-component")];

    if (cards.length === 0) {
        const isGoodCard = (element) => {
            if (!element || !(element instanceof HTMLElement)) return false;
            const text = norm(element.innerText);
            if (text.length < 40) return false;
            const checkButtons = [...element.querySelectorAll("button")]
                .filter(b => /check answer/i.test(norm(b.innerText)));
            return checkButtons.length === 1;
        };

        const buttons = [...document.querySelectorAll("button")]
            .filter(b => /check answer/i.test(norm(b.innerText)));

        const seen = new Set();
        for (const button of buttons) {
            let element = button;
            for (let i = 0; i < 12 && element; i++, element = element.parentElement) {
                if (isGoodCard(element) && !seen.has(element)) {
                    seen.add(element);
                    cards.push(element);
                    break;
                }
            }
        }
    }

    const results = [];

    for (const card of cards) {
        try {
            const cardText = norm(card.innerText);
            if (cardText.length < 20) continue;

            // ------------------------------------------------
            // Number badge: the header shows a small circular
            // badge with an *inline* style containing
            // "border-radius: 50%". Option letter badges use a
            // Tailwind class instead of inline style, so this
            // selector reliably isolates the header badge.
            // ------------------------------------------------
            let pageNumber = "";
            const badge = card.querySelector('div[style*="border-radius: 50%"]');
            if (badge) pageNumber = norm(badge.innerText);

            // ------------------------------------------------
            // Exam / year / date / shift line
            // ------------------------------------------------
            const examLineEl = card.querySelector(".font-semibold");
            const examLine = examLineEl ? norm(examLineEl.innerText) : "";

            // ------------------------------------------------
            // Type badge + marks (e.g. "MCQ (Single Correct
            // Answer)", "+4", "-1")
            // ------------------------------------------------
            let qtypeLabel = "";
            let marksPositive = "";
            let marksNegative = "";

            const badgeRow = examLineEl && examLineEl.parentElement
                ? examLineEl.parentElement.querySelector(".text-xs")
                : null;

            if (badgeRow) {
                for (const chip of badgeRow.children) {
                    const t = norm(chip.innerText);
                    if (/^\+\d+/.test(t)) marksPositive = t;
                    else if (/^-\d+/.test(t)) marksNegative = t;
                    else if (t) qtypeLabel = t;
                }
            }

            if (!qtypeLabel) {
                if (/MCQ\s*\(More than One Correct Answer\)/i.test(cardText)) {
                    qtypeLabel = "MCQ (More than One Correct Answer)";
                } else if (/MCQ\s*\(Single Correct Answer\)/i.test(cardText)) {
                    qtypeLabel = "MCQ (Single Correct Answer)";
                } else if (/Numerical/i.test(cardText)) {
                    qtypeLabel = "Numerical";
                } else {
                    qtypeLabel = "Unknown";
                }
            }

            // ------------------------------------------------
            // Options container (absent for Numerical questions)
            // ------------------------------------------------
            const optionsContainer = card.querySelector(".options");

            // ------------------------------------------------
            // Question body: elements carrying the "question"
            // class that are NOT inside the options container
            // (each option's content div also has class
            // "question", so it must be excluded explicitly).
            // ------------------------------------------------
            const questionEls = [...card.querySelectorAll(".question")].filter(
                el => !(optionsContainer && optionsContainer.contains(el))
            );

            let questionHtml = "";
            for (const el of questionEls) {
                const clone = cleanFragment(el.cloneNode(true));
                questionHtml += clone.innerHTML;
            }

            if (!questionHtml && questionEls.length === 0) {
                // Extremely defensive fallback: nothing matched
                // "question" class at all, use the whole card
                // minus header/options as a last resort.
                const clone = cleanFragment(card.cloneNode(true));
                clone.querySelectorAll(".options").forEach(n => n.remove());
                questionHtml = clone.innerHTML;
            }

            // ------------------------------------------------
            // Options
            // ------------------------------------------------
            const options = [];
            if (optionsContainer) {
                const optionEls = [...optionsContainer.children].filter(
                    el => el.getAttribute("role") === "button"
                );

                for (const optEl of optionEls) {
                    const kids = [...optEl.children];
                    const letter = kids[0] ? norm(kids[0].innerText) : "";
                    const contentEl = kids[1] || null;
                    const clone = contentEl ? cleanFragment(contentEl.cloneNode(true)) : null;
                    options.push({
                        letter: letter,
                        html: clone ? clone.innerHTML : "",
                    });
                }
            }

            results.push({
                cardText: cardText,
                pageNumber: pageNumber,
                examLine: examLine,
                qtypeLabel: qtypeLabel,
                marksPositive: marksPositive,
                marksNegative: marksNegative,
                questionHtml: questionHtml,
                options: options,
            });

        } catch (err) {
            // Never let one bad card kill the whole extraction.
            console.warn("Card extraction failed:", err);
        }
    }

    return results;
}
"""


# ============================================================
# PARSE THE EXAM LINE
#
# Example inputs:
#   "JEE Main 2026 (Online) 6th April Evening Shift"
#   "JEE Main 2019 (Online) 11th January Evening Slot"
# ============================================================

_EXAM_LINE_RE = re.compile(
    r"""
    ^(?P<exam>JEE\ Main|AIEEE)
    \s+(?P<year>\d{4})
    \s*(?:\(Online\)|\(Offline\))?
    \s*(?P<rest>.*)$
    """,
    re.I | re.X,
)


def _parse_exam_line(exam_line: str) -> tuple[str, str, str]:
    match = _EXAM_LINE_RE.match(exam_line.strip())

    if not match:
        return ("JEE Main", "", exam_line.strip())

    exam = match.group("exam")
    year = match.group("year")
    date_shift = match.group("rest").strip()

    return (exam, year, date_shift)


# ============================================================
# CREATE QUESTION SIGNATURE (for de-duplication)
# ============================================================
#
# IMPORTANT: this must NOT be built from the card's raw visible
# text. The source site prints a small circular badge (e.g. "1",
# "2", "3") showing the question's position *on that page*, and
# that badge is part of a card's innerText. Two cards with
# byte-for-byte identical question/options content but different
# badge numbers would otherwise hash differently and slip past
# de-duplication (this is what caused the same question to be
# kept 2-3 times in a row in the output PDF).
#
# Instead, the signature is built only from the structured pieces
# that actually represent the question's content: the exam/date
# line plus the cleaned question HTML plus each option's cleaned
# HTML. None of these ever contain the page-position badge.
#
# SECOND GOTCHA: any question whose options are math (rendered by
# MathJax as inline <svg>, e.g. "C7H14O8") rather than a raster
# <img>, still won't dedupe correctly from HTML alone. MathJax
# gives every glyph/definition an auto-incrementing internal id
# (e.g. id="MJX-14-TEX-N-31") and reuses it via
# <use xlink:href="#MJX-14-TEX-N-31">. That counter is
# page-global, so the exact same formula rendered on two different
# question pages serializes to different HTML purely because of
# these id numbers - even though the formula is visually and
# semantically identical. Left unstripped, this silently defeated
# the fix above for any math-only (non-diagram) duplicate, which
# is why questions like the "A/B formulas" reaction-sequence ones
# kept reappearing 2-4 times in the output PDF.
#
# So before hashing, every id="..." and every xlink:href="#..." /
# href="#..." pointing at one of MathJax's own ids is normalised
# away. This only affects the string used to compute the
# signature - the real HTML kept for display is untouched, so the
# <use> references there still resolve correctly.

_MJX_ID_RE = re.compile(r'\bid="[^"]*"')
_MJX_HREF_RE = re.compile(r'\b(?:xlink:href|href)="#[^"]*"')


def _normalize_for_signature(fragment_html: str) -> str:
    text = _MJX_ID_RE.sub("", fragment_html or "")
    text = _MJX_HREF_RE.sub("", text)
    return text


def _signature(exam_line: str, question_html: str, options_html: list[str]) -> str:
    parts = [exam_line or ""] + [question_html or ""] + list(options_html)
    normalized = [_normalize_for_signature(p) for p in parts]
    text = re.sub(r"\s+", " ", "|".join(normalized)).strip().lower()
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


# ============================================================
# DIAGRAM DETECTION
#
# A "diagram" is a real figure — a raster image (<img>, e.g. a
# structural formula or reaction scheme uploaded as a picture) or
# an inline vector diagram (<svg>, e.g. a hand-drawn circuit or
# graph). MathJax's own <svg> output (rendered equations, always
# wrapped in <mjx-container>) is typeset math, not a diagram, and
# must NOT count.
# ============================================================

def _contains_diagram(fragment_html: str) -> bool:
    if not fragment_html:
        return False
    if "<img" in fragment_html:
        return True
    if "<svg" in fragment_html:
        soup = BeautifulSoup(fragment_html, "html.parser")
        for svg in soup.find_all("svg"):
            if svg.find_parent("mjx-container") is None:
                return True
    return False


def has_diagram(question: "Question") -> bool:
    if _contains_diagram(question.question_html):
        return True
    return any(_contains_diagram(opt.html) for opt in question.options)


# ============================================================
# DISCOVER QUESTION URLS
# ============================================================

async def discover_question_urls(page: Page, chapter_url: str) -> list[str]:
    print()
    print("=" * 70)
    print("DISCOVERING QUESTION URLS")
    print("=" * 70)
    print(f"Opening: {chapter_url}")

    await page.goto(chapter_url, wait_until="domcontentloaded", timeout=45_000)
    await page.wait_for_timeout(2000)

    try:
        await page.locator('a[href*="/past-years/jee/question/"]').first.wait_for(
            state="attached", timeout=15_000
        )
    except Exception:
        print("WARNING: No question link appeared within the waiting period.")

    urls = await page.locator('a[href*="/past-years/jee/question/"]').evaluate_all(
        "elements => elements.map(e => e.href).filter(Boolean)"
    )

    unique_urls: list[str] = []
    seen: set[str] = set()

    for url in urls:
        url = url.split("#")[0]
        if url not in seen:
            seen.add(url)
            unique_urls.append(url)

    print(f"\nQuestion URLs discovered: {len(unique_urls)}")
    for index, url in enumerate(unique_urls[:10], start=1):
        print(f"{index}. {url}")
    if len(unique_urls) > 10:
        print(f"... and {len(unique_urls) - 10} more")

    return unique_urls


# ============================================================
# SCRAPE ONE QUESTION URL (with retries + a real wait for MathJax)
# ============================================================

async def _wait_for_math(page: Page) -> None:
    """Wait until MathJax has finished typesetting (or give up
    quietly after a few seconds) so equations aren't captured
    half-rendered."""
    try:
        await page.wait_for_function(
            """
            () => {
                const containers = document.querySelectorAll('mjx-container');
                if (containers.length === 0) return true;  // no math on this page
                return [...containers].every(c => c.querySelector('svg'));
            }
            """,
            timeout=8_000,
        )
    except Exception:
        pass

    # Small extra buffer for images / layout to settle.
    await page.wait_for_timeout(500)


async def scrape_question_url(
    context: BrowserContext,
    url: str,
    retries: int = 2,
) -> list[Question]:
    last_error: Exception | None = None

    for attempt in range(1, retries + 1):
        page = await context.new_page()
        try:
            print(f"\nOpening question page (attempt {attempt}/{retries}):\n{url}")

            await page.goto(url, wait_until="domcontentloaded", timeout=45_000)

            try:
                await page.locator(".question-component").first.wait_for(
                    state="attached", timeout=15_000
                )
            except Exception:
                pass

            await _wait_for_math(page)

            cards: list[dict[str, Any]] = await page.evaluate(EXTRACT_JS)
            print(f"Found {len(cards)} question card(s)")

            result: list[Question] = []

            for card in cards:
                exam, year, date_shift = _parse_exam_line(card.get("examLine", ""))
                qtype = card.get("qtypeLabel", "Unknown")

                option_cards = card.get("options", [])
                result.append(
                    Question(
                        signature=_signature(
                            card.get("examLine", ""),
                            card.get("questionHtml", ""),
                            [o.get("html", "") for o in option_cards],
                        ),
                        section=qtype,
                        qtype=qtype,
                        page_number=card.get("pageNumber", ""),
                        exam=exam,
                        year=year,
                        date_shift=date_shift,
                        marks_positive=card.get("marksPositive", ""),
                        marks_negative=card.get("marksNegative", ""),
                        question_html=card.get("questionHtml", ""),
                        options=[
                            Option(letter=o.get("letter", ""), html=o.get("html", ""))
                            for o in card.get("options", [])
                        ],
                        source_url=url,
                    )
                )

            return result

        except Exception as error:
            last_error = error
            print(f"[WARN] Attempt {attempt} failed for {url}\nReason: {error}")

        finally:
            await page.close()

    print(f"[ERROR] Could not scrape after {retries} attempt(s): {url}\nReason: {last_error}")
    return []


# ============================================================
# MAIN SCRAPER
# ============================================================

async def scrape(config) -> list[Question]:
    print()
    print("=" * 70)
    print("STARTING EXAMSIDE SCRAPER")
    print("=" * 70)

    async with async_playwright() as p:
        launch_kwargs: dict[str, Any] = {"headless": config.headless}
        try:
            browser = await p.chromium.launch(channel="chrome", **launch_kwargs)
            print("Browser: Google Chrome")
        except Exception:
            # Google Chrome isn't installed on this machine; fall back to
            # Playwright's bundled Chromium (run `python -m playwright
            # install chromium` once if this path is taken).
            browser = await p.chromium.launch(**launch_kwargs)
            print("Browser: Playwright Chromium (Chrome channel unavailable)")

        context = await browser.new_context(
            viewport={"width": 1440, "height": 1100},
            device_scale_factor=1,
            locale="en-IN",
        )

        index = await context.new_page()
        try:
            urls = await discover_question_urls(index, config.url)
        finally:
            await index.close()

        if config.limit is not None:
            urls = urls[: config.limit]
            print(f"\nTEST MODE: processing only {len(urls)} URL(s)")

        if not urls:
            print("\nERROR: No question URLs found.")
            await context.close()
            await browser.close()
            return []

        print(f"\nProcessing {len(urls)} question URL(s)")

        semaphore = asyncio.Semaphore(max(1, config.workers))
        all_questions: list[Question] = []
        failures: list[str] = []

        # Shared across workers. Safe without a lock: asyncio is
        # single-threaded/cooperative, and nothing awaits between the
        # membership check and the insert below, so two workers can
        # never interleave on the same signature.
        seen_signatures: set[str] = set()

        diagrams_only = getattr(config, "diagrams_only", False)

        async def worker(url: str, index_number: int):
            async with semaphore:
                cards = await scrape_question_url(context, url)
                if not cards:
                    failures.append(url)

                new_count = 0
                dup_count = 0
                skipped_no_diagram = 0

                for question in cards:
                    if question.signature in seen_signatures:
                        dup_count += 1
                        continue

                    if diagrams_only and not has_diagram(question):
                        seen_signatures.add(question.signature)
                        skipped_no_diagram += 1
                        continue

                    seen_signatures.add(question.signature)
                    all_questions.append(question)
                    new_count += 1

                status = f"[{index_number}/{len(urls)}] {new_count} new"
                if dup_count:
                    status += f", {dup_count} duplicate (already have)"
                if skipped_no_diagram:
                    status += f", {skipped_no_diagram} skipped (no diagram)"
                print(status)

        await asyncio.gather(
            *(worker(url, i) for i, url in enumerate(urls, start=1))
        )

        await context.close()
        await browser.close()

    print()
    print("=" * 70)
    print("DONE")
    print("=" * 70)
    print(f"Unique questions kept : {len(all_questions)}")

    if failures:
        print(f"\nWARNING: {len(failures)} URL(s) returned no data even after retries:")
        for url in failures[:10]:
            print(f"  - {url}")
        if len(failures) > 10:
            print(f"  ... and {len(failures) - 10} more")

    return all_questions


# ============================================================
# SAVE JSON
# ============================================================

def save_json(questions: list[Question], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = [asdict(question) for question in questions]
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nJSON saved to: {path}")


def load_json(path: Path) -> list[Question]:
    data = json.loads(path.read_text(encoding="utf-8"))
    questions = []
    for item in data:
        options = [Option(**o) for o in item.get("options", [])]
        item = {**item, "options": options}
        questions.append(Question(**item))
    return questions
