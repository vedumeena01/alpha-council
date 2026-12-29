"""Result files that one program writes while another reads them."""

import json
import os
from pathlib import Path
from time import sleep


def save_json(path: Path, data: dict, *, tries: int = 40) -> bool:
    """Replace the file as a whole. Windows refuses this for a moment while someone reads it, so try again."""
    pending = path.with_name(path.name + ".partial")
    for left in reversed(range(tries)):
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            pending.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
            os.replace(pending, path)
            return True
        except OSError:
            if left:
                sleep(0.05)
    return False


def read_json(path: Path) -> dict:
    """Read the file, also while it is being replaced."""
    for _ in range(5):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except PermissionError:
            sleep(0.02)
    return json.loads(path.read_text(encoding="utf-8"))
