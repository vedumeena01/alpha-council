"""Start the real-market paper bot, record and replay market days, check Dhan access, or read telemetry."""

import argparse
from contextlib import closing
from datetime import timedelta
import json
from pathlib import Path
import signal
import sqlite3
from threading import Event

from alphacouncil.data.dhan import DhanMarketDataProvider
from alphacouncil.data.provider import MarketDataAccessError, MarketDataError, MarketDataProvider, StaleMarketData
from alphacouncil.live.alerts import watch
from alphacouncil.live.calendar import IST, NseCalendar
from alphacouncil.live.config import LivePaperConfig
from alphacouncil.live.ledger import PaperLedger
from alphacouncil.live.replay import Replay, ReplayError, load_market, record
from alphacouncil.live.runtime import LivePaperRuntime, RecordedAccountError, utc_now
from alphacouncil.live.store import LiveStore
from alphacouncil.live.telemetry import read_candles, read_telemetry


def diagnose(
    provider: MarketDataProvider, calendar: NseCalendar, symbol: str, *, check_stream: bool,
) -> dict:
    now = utc_now()
    today = now.astimezone(IST).date()
    candles = provider.history(symbol, today - timedelta(days=14), today)
    if not candles:
        raise MarketDataAccessError("Authenticated history returned no candles for the diagnostic symbol")
    result = {"symbol": symbol, "history": "OK", "last_completed_session": candles[-1].session.isoformat()}
    if not check_stream:
        result["stream"] = "NOT_REQUESTED"
        return result
    session = calendar.active(utc_now())
    if session is None:
        raise StaleMarketData("History succeeded. A scheduled NSE session is required for the streaming check")
    with closing(provider.stream([symbol])) as ticks:
        tick = next(ticks, None)
        if tick is None or tick.symbol != symbol or not session.contains(tick.timestamp):
            raise StaleMarketData("History succeeded. No current-session trade arrived during the streaming check")
        result["stream"] = "OK"
        result["market_data_exchange_utc"] = tick.timestamp.isoformat()
        result["market_data_received_utc"] = utc_now().isoformat()
    return result


def replay(args: argparse.Namespace, config: LivePaperConfig, stop: Event) -> None:
    market = load_market(args.data, config.security_ids)
    config = config.model_copy(update={"security_ids": market.security_ids, "calendar": None})
    with closing(LiveStore(args.db, config)) as store:
        Replay(market, store, config, args.sessions).run(args.seconds, stop, lambda state: print(
            f"{state.session} equity {store_equity(state, config):,.2f} "
            f"holdings {len(state.positions)} orders {len(state.orders)}", flush=True,
        ))


def store_equity(state, config: LivePaperConfig) -> float:
    return PaperLedger(config).valuation(state)[0]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run")
    check = commands.add_parser("check")
    telemetry = commands.add_parser("telemetry")
    alerts = commands.add_parser("alerts")
    recorder = commands.add_parser("record", help="Save completed Dhan market days to a file")
    player = commands.add_parser("replay", help="Run the engine on recorded prices with a simulated clock")
    for command in (run, check, alerts, recorder, player):
        command.add_argument("--config", type=Path, required=True, help="Local JSON with no credentials")
    for command in (run, telemetry, alerts, player):
        command.add_argument("--db", type=Path, required=True)
    check.add_argument("--symbol")
    check.add_argument("--stream", action="store_true", help="Also verify a fresh trade during NSE hours")
    telemetry.add_argument("--candles", metavar="SYMBOL", help="Return stored daily candles for one symbol")
    alerts.add_argument("--log", type=Path, required=True, help="Append alerts to this JSON Lines file")
    recorder.add_argument("--out", type=Path, required=True)
    recorder.add_argument("--sessions", type=int, default=20, choices=range(1, 41), metavar="1-40")
    recorder.add_argument("--minutes", type=int, default=5, choices=(1, 5, 15, 25, 60))
    player.add_argument("--data", type=Path, required=True, help="A recording, or a folder of cached daily candles")
    player.add_argument("--sessions", type=int, default=60)
    player.add_argument("--seconds", type=float, default=4.0, help="Real seconds per recorded session, up to 30")
    args = parser.parse_args()
    if args.command == "replay" and not (args.sessions > 0 and 0 <= args.seconds <= 30):
        parser.error("Use at least one session and 0 to 30 seconds per session")

    try:
        if args.command == "telemetry":
            payload = read_candles(args.db, args.candles) if args.candles else read_telemetry(args.db)
            print(json.dumps(payload, allow_nan=False))
            return 0
        config = LivePaperConfig.load(args.config)
        calendar = config.calendar.build() if config.calendar else NseCalendar()
        stop = Event()
        if args.command in ("run", "alerts", "replay"):
            signal.signal(signal.SIGINT, lambda *_: stop.set())
            signal.signal(signal.SIGTERM, lambda *_: stop.set())
        if args.command == "alerts":
            watch(args.db, calendar, args.log, stop)
            return 0
        if args.command == "replay":
            replay(args, config, stop)
            return 0
        provider = DhanMarketDataProvider(
            config.security_ids, stale_after=config.stale_after_seconds, reconnect_attempts=0,
        )
        if args.command == "check":
            symbol = args.symbol or next(iter(config.security_ids))
            print(json.dumps(diagnose(provider, calendar, symbol, check_stream=args.stream)))
            return 0

        if args.command == "record":
            print(json.dumps(record(
                provider, config, args.out, sessions=args.sessions, minutes=args.minutes,
                today=utc_now().astimezone(IST).date(), report=lambda symbol: print(f"Recorded {symbol}", flush=True),
            )))
            return 0

        with closing(LiveStore(args.db, config)) as store:
            runtime = LivePaperRuntime(store, config, calendar)
            runtime.run(provider, stop)
            runtime.cycle(utc_now(), stopping=True)
        return 0
    except (ReplayError, RecordedAccountError) as exc:
        parser.exit(2, f"{exc}\n")
    except MarketDataError as exc:
        parser.exit(2, f"Dhan data check failed: {exc}\n")
    except (OSError, ValueError, sqlite3.Error):
        # Configuration validation may echo rejected input, including misplaced credentials.
        parser.exit(2, "Unable to open or validate the local paper configuration or database.\n")


if __name__ == "__main__":
    raise SystemExit(main())
