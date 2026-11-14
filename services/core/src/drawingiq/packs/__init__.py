"""Project packs: a project's legend as data (code tables, grammars, symbols, gaps)."""

import json
from functools import lru_cache
from importlib import resources
from typing import Any

TEMPLATES = {"kaneka": "kaneka/legend.json"}


@lru_cache
def load_template(name: str) -> dict[str, Any]:
    if name not in TEMPLATES:
        raise KeyError(f"unknown pack template: {name}")
    text = resources.files(__package__).joinpath(TEMPLATES[name]).read_text(encoding="utf-8")
    return json.loads(text)
