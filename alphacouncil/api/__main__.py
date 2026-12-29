"""CLI launcher for the Alpha Council V2 read-only dashboard API server."""

import argparse
import os
from starlette.middleware.trustedhost import TrustedHostMiddleware
import uvicorn

from alphacouncil.api.app import create_app
from alphacouncil.paper_runtime import DEFAULT_SYMBOLS

_LOCAL = ("127.0.0.1", "localhost")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=os.getenv("ALPHACOUNCIL_DB_PATH", "paper_replay.sqlite3"))
    parser.add_argument("--live-db", default=os.getenv("ALPHACOUNCIL_LIVE_DB_PATH", "live_paper.sqlite3"))
    parser.add_argument("--momentum-db", default=os.getenv("ALPHACOUNCIL_MOMENTUM_DB_PATH", "momentum_paper.sqlite3"))
    parser.add_argument("--drills", default=os.getenv("ALPHACOUNCIL_DRILLS_PATH", "paper_records/safety_drills.json"))
    parser.add_argument("--rehearsal", default=os.getenv("ALPHACOUNCIL_REHEARSAL_PATH", "paper_records/rehearsal.json"))
    parser.add_argument("--equity", type=float, default=float(os.getenv("ALPHACOUNCIL_REPLAY_EQUITY", "100000")))
    parser.add_argument("--seed", type=int, default=int(os.getenv("ALPHACOUNCIL_REPLAY_SEED", "42")))
    parser.add_argument("--bars", type=int, default=int(os.getenv("ALPHACOUNCIL_REPLAY_BARS", "150")))
    parser.add_argument("--symbols", default=",".join(DEFAULT_SYMBOLS))
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    symbols = tuple(s.strip().upper() for s in args.symbols.split(",") if s.strip())
    application = create_app(
        db_path=args.db,
        live_db_path=args.live_db,
        momentum_db_path=args.momentum_db,
        drills_path=args.drills,
        rehearsal_path=args.rehearsal,
        equity=args.equity,
        seed=args.seed,
        bars=args.bars,
        symbols=symbols,
    )
    if args.host in _LOCAL:
        # Without this, a web page open in the same browser could point its own name here and read the account.
        application.add_middleware(TrustedHostMiddleware, allowed_hosts=list(_LOCAL))
    uvicorn.run(application, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
