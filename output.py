"""
Serialise matched pairs to a JSON file in the same format as example.json.
"""

import json
from dataclasses import asdict

from config import OUTPUT_FILE
from models import Pair


def write_pairs(pairs: list[Pair], path: str = OUTPUT_FILE) -> None:
    data = {"pairs": [asdict(p) for p in pairs]}
    with open(path, "w") as fh:
        json.dump(data, fh, indent=2)
    print(f"Wrote {len(pairs)} pairs to {path}")
