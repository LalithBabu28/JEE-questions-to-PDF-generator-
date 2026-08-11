from dataclasses import dataclass
from pathlib import Path


@dataclass
class Config:
    url: str
    output_dir: Path = Path("output")
    data_dir: Path = Path("data")
    workers: int = 3
    limit: int | None = None
    no_pdf: bool = False
    headless: bool = True
    timeout_ms: int = 45_000
    diagrams_only: bool = False
