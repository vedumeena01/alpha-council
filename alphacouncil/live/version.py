"""Identify the exact trading rules behind each order in the paper record."""

from hashlib import sha256
from pathlib import Path

_PACKAGE = Path(__file__).resolve().parents[1]
_RULES = (
    "alpha/sector_engine.py", "alpha/zone_engine.py", "execution/entry_rules.py", "execution/friction.py",
    "execution/paper_trader.py", "live/corporate_actions.py", "live/ledger.py", "live/runtime.py",
    "live/strategy.py", "risk/kill_switch.py", "risk/pre_trade.py",
)


def _strategy_version() -> str:
    digest = sha256()
    for name in _RULES:
        # Git may check the same source out with either line ending.
        digest.update(name.encode() + b"\0" + (_PACKAGE / name).read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()[:12]


STRATEGY_VERSION = _strategy_version()
