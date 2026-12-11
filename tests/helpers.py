"""Shared test data: captured API answers and the prototype's sample data."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).resolve().parent / "fixtures"
TIPS = json.loads((FIXTURES / "prototype" / "tips.json").read_text())
AS_OF = TIPS["as_of"]


def raw(name: str, samples: bool = False) -> dict:
    folder = FIXTURES / ("samples" if samples else "prototype/raw")
    return json.loads((folder / f"{name}.json").read_text())


def _sample_data() -> dict:
    text = (ROOT / "webapp" / "js" / "sample-data.js").read_text()
    start = text.index("window.SAMPLE = ") + len("window.SAMPLE = ")
    return json.loads(text[start:].rstrip().rstrip(";"))


SAMPLE = _sample_data()
