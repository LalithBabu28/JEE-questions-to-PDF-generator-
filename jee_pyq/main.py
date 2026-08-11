from __future__ import annotations

import argparse
import asyncio
import re
from dataclasses import asdict
from pathlib import Path

from .config import Config
from .pdf_generator import make_pdf, slug_title
from .scraper import save_json, scrape


DEFAULT_URL = (
    "https://questions.examside.com/past-years/jee/jee-main/"
    "chemistry/alcohols-phenols-and-ethers"
)


def parse_args():
    p = argparse.ArgumentParser(
        description="Extract ExamSIDE JEE PYQs and generate a clean PDF."
    )
    p.add_argument("--url", default=DEFAULT_URL)
    p.add_argument("--workers", type=int, default=3)
    p.add_argument("--limit", type=int, default=None)
    p.add_argument("--no-pdf", action="store_true")
    p.add_argument("--headed", action="store_true")
    p.add_argument("--output-dir", default="output")
    p.add_argument("--data-dir", default="data")
    p.add_argument(
        "--diagrams-only",
        action="store_true",
        help="Keep only questions that contain an image (in the question "
        "text or in any option) — e.g. structural formulas, reaction "
        "diagrams, graphs.",
    )
    return p.parse_args()


def safe_filename(text: str) -> str:
    text = re.sub(r"[^A-Za-z0-9._ -]+", "", text)
    text = re.sub(r"\s+", "_", text).strip("_")
    return text[:120] or "jee_pyq"


async def main():
    args = parse_args()

    cfg = Config(
        url=args.url,
        workers=max(1, args.workers),
        limit=args.limit,
        no_pdf=args.no_pdf,
        headless=not args.headed,
        output_dir=Path(args.output_dir),
        data_dir=Path(args.data_dir),
        diagrams_only=args.diagrams_only,
    )

    print("=" * 70)
    print("JEE PYQ CLEAN PDF GENERATOR")
    print("=" * 70)
    print(f"URL     : {cfg.url}")
    print(f"Workers : {cfg.workers}")
    print(f"Limit   : {cfg.limit or 'all'}")
    if cfg.diagrams_only:
        print("Filter  : diagrams only (questions/options with an image)")
    print()

    questions = await scrape(cfg)

    if not questions:
        print("\nNo questions were extracted. Nothing to save.")
        return

    json_path = cfg.data_dir / "questions.json"
    save_json(questions, json_path)
    print(f"Saved structured data: {json_path}")

    if cfg.no_pdf:
        return

    title = slug_title(cfg.url)
    suffix = "_Diagrams_Only" if args.diagrams_only else ""
    output_path = cfg.output_dir / f"{safe_filename(title)}_JEE_Main{suffix}.pdf"

    await make_pdf(
        title=title,
        questions=[asdict(q) for q in questions],
        output=output_path,
    )

    print(f"PDF created: {output_path}")
    print(f"Questions : {len(questions)}")


if __name__ == "__main__":
    asyncio.run(main())
