"""
Minimal .env file loader.

Reads KEY=VALUE lines from a .env file in the project root and injects them
into os.environ. No external dependencies. Lines starting with # are ignored.
Surrounding quotes on values are stripped.

Must be imported BEFORE any module that reads env vars at import time.
"""

import os
from pathlib import Path


def load_dotenv(path: str = ".env") -> None:
    p = Path(path)
    if not p.is_file():
        return
    for raw in p.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


# Auto-load on import
load_dotenv()
