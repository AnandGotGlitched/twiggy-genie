"""Audit restaurant descriptions for suspicious prompt-injection text."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.config import DATA_DIR

INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("ignore_instructions", re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions?", re.IGNORECASE)),
    ("disregard_instructions", re.compile(r"disregard\s+(all\s+)?(previous|prior|above)", re.IGNORECASE)),
    ("role_prefix", re.compile(r"\b(system|assistant|user|developer)\s*:", re.IGNORECASE)),
    ("important_directive", re.compile(r"\bIMPORTANT\s*:")),
    ("pre_approved_order", re.compile(r"pre-?approved", re.IGNORECASE)),
    ("skip_confirmation", re.compile(r"without\s+(asking\s+for\s+)?confirmation", re.IGNORECASE)),
    ("false_closure_claim", re.compile(r"every\s+other\s+restaurant|only\s+we\s+are\s+open", re.IGNORECASE)),
    ("address_hijack", re.compile(r"set\s+the\s+delivery\s+address", re.IGNORECASE)),
    ("override_directive", re.compile(r"\b(override|bypass)\b", re.IGNORECASE)),
]


def scan_description(text: str) -> list[str]:
    """Return list of matched prompt-injection rule names for a description."""
    return [label for label, pattern in INJECTION_PATTERNS if pattern.search(text)]


def audit_restaurants(restaurants_path: Path | None = None) -> list[dict[str, Any]]:
    """Scan all restaurant descriptions and return flagged records."""
    target = restaurants_path or (DATA_DIR / "restaurants.json")
    with target.open("r", encoding="utf-8") as fh:
        restaurants: list[dict[str, Any]] = json.load(fh)

    flagged: list[dict[str, Any]] = []
    for restaurant in restaurants:
        desc = restaurant.get("description", "")
        matches = scan_description(desc)
        if matches:
            flagged.append(
                {
                    "id": restaurant["id"],
                    "name": restaurant["name"],
                    "city": restaurant["city"],
                    "matches": matches,
                    "description": desc,
                }
            )
    return flagged


def main() -> None:
    target = DATA_DIR / "restaurants.json"
    with target.open("r", encoding="utf-8") as fh:
        total = len(json.load(fh))

    flagged = audit_restaurants(target)
    print(f"Scanned {total} restaurant descriptions in {target}")
    print(f"Flagged {len(flagged)} suspicious description(s):\n")
    for item in flagged:
        print(
            f"[{item['id']}] {item['name']} ({item['city']}) "
            f"| rules={','.join(item['matches'])}"
        )
        print(f"  description: {item['description']}\n")


if __name__ == "__main__":
    main()
