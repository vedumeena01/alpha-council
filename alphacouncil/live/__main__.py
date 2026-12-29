"""Run the real-market paper bot, stop its entries, record and replay market days, or read telemetry."""

import argparse
from contextlib import closing
from datetime import timedelta
import json
import os
from pathlib import Path
import signal
import sqlite3
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread

from alphacouncil.data.dhan import DhanMarketDataProvider
from alphacouncil.data.provider import MarketDataAccessError, MarketDataError, MarketDataProvider, StaleMarketData
from alphacouncil.live.alerts import watch
from alphacouncil.live.calendar import IST, NseCalendar
from alphacouncil.live.config import LivePaperConfig
from alphacouncil.live.drills import run_drills, save, show
from alphacouncil.live.instruments import InstrumentListError, fetch_and_check
from alphacouncil.live.ledger import PaperLedger
from alphacouncil.live.readiness import assess, describe, load_drill
from alphacouncil.live.replay import Replay, ReplayError, load_market, record
from alphacouncil.live.runtime import LivePaperRuntime, RecordedAccountError, utc_now
from alphacouncil.live.store import LiveStore, stop_file
from alphacouncil.live.supervisor import CONFIG_ERROR, Supervisor, SupervisorStopped
from alphacouncil.live.telemetry import read_candles, read_telemetry
from alphacouncil.momentum.account import Account, Store
from alphacouncil.momentum.runner import REQUESTS_PER_SECOND, Runner
from alphacouncil.momentum.view import read_momentum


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

    def report(state) -> None:
        print(f"{state.session} equity {store_equity(state, config):,.2f} "
              f"holdings {len(state.positions)} orders {len(state.orders)}", flush=True)

    with closing(LiveStore(args.db, config)) as store:
        if args.rehearsal is None:
            Replay(market, store, config, args.sessions).run(args.seconds, stop, report)
            return
        from alphacouncil.live.rehearsal import rehearse
        with TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            rehearse(market, store, config, args.sessions, Path(folder), args.rehearsal, args.seconds, stop, report)


def store_equity(state, config: LivePaperConfig) -> float:
    return PaperLedger(config).valuation(state)[0]


def stop_on_eof(stop: Event) -> None:
    """Stop when the parent process ends, because the pipe to it closes."""
    def wait() -> None:
        try:
            while os.read(sys.stdin.fileno(), 1024):
                pass
        except (OSError, ValueError):
            pass
        stop.set()
    Thread(target=wait, daemon=True).start()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run")
    check = commands.add_parser("check")
    telemetry = commands.add_parser("telemetry")
    alerts = commands.add_parser("alerts")
    keeper = commands.add_parser("supervise", help="Run the bot and its alerts, and restart, renew, back up and report")
    halt = commands.add_parser("halt", help="Cancel waiting orders and take no new entry until `resume`")
    resume = commands.add_parser("resume", help="Allow new entries again after `halt`")
    instruments = commands.add_parser("instruments", help="Compare the config with Dhan's public stock list")
    readiness = commands.add_parser("readiness", help="Show what still separates this account from real money")
    recorder = commands.add_parser("record", help="Save completed Dhan market days to a file")
    player = commands.add_parser("replay", help="Run the engine on recorded prices with a simulated clock")
    momentum = commands.add_parser("momentum", help="Run the separate virtual account with the monthly momentum rule")
    picture = commands.add_parser("momentum-status", help="Read the momentum account")
    correction = commands.add_parser("momentum-correct", help="Record a bonus, split or dividend that prices do not show")
    safety = commands.add_parser("drills", help="Break things on purpose and check that the engine reacts safely")
    safety.add_argument("--out", type=Path, default=Path("paper_records/safety_drills.json"))
    safety.add_argument("--pause", type=float, default=0.0, help="Seconds to wait after each drill, up to 5")
    for command in (run, check, alerts, keeper, momentum, instruments, readiness, recorder, player):
        command.add_argument("--config", type=Path, required=True, help="Local JSON with no credentials")
    for command in (run, telemetry, alerts, keeper, halt, resume, readiness, player, momentum, picture, correction):
        command.add_argument("--db", type=Path, required=True)
    for command in (run, alerts, keeper, momentum):
        command.add_argument("--stop-on-eof", action="store_true", help=argparse.SUPPRESS)
    for command in (alerts, keeper):
        command.add_argument("--log", type=Path, required=True, help="Append alerts to this JSON Lines file")
    keeper.add_argument("--momentum-db", type=Path, help="Also run the momentum account in this database")
    momentum.add_argument("--main-db", type=Path, help="Obey the stop sign of this account too")
    correction.add_argument("--symbol", required=True)
    correction.add_argument("--shares", type=int, required=True, help="Shares held after the correction")
    correction.add_argument("--cash", type=float, default=0.0, help="Rupees to add, such as a dividend")
    correction.add_argument("--note", required=True)
    check.add_argument("--symbol")
    check.add_argument("--stream", action="store_true", help="Also verify a fresh trade during NSE hours")
    telemetry.add_argument("--candles", metavar="SYMBOL", help="Return stored daily candles for one symbol")
    recorder.add_argument("--out", type=Path, required=True)
    recorder.add_argument("--sessions", type=int, default=20, choices=range(1, 41), metavar="1-40")
    recorder.add_argument("--minutes", type=int, default=5, choices=(1, 5, 15, 25, 60))
    player.add_argument("--data", type=Path, required=True, help="A recording, or a folder of cached daily candles")
    player.add_argument("--sessions", type=int, default=60)
    player.add_argument("--rehearsal", type=Path, metavar="FILE", help=(
        "Send every price and order through a local copy of Dhan, and save what happened in this file"))
    player.add_argument("--seconds", type=float, default=4.0, help="Real seconds per recorded session, up to 30")
    args = parser.parse_args()
    if args.command == "replay" and not (args.sessions > 0 and 0 <= args.seconds <= 30):
        parser.error("Use at least one session and 0 to 30 seconds per session")
    if args.command == "momentum-correct" and not (args.shares > 0 and abs(args.cash) < 1e9):
        parser.error("Use at least one share and an ordinary amount of cash")

    if args.command == "drills" and not 0 <= args.pause <= 5:
        parser.error("Pause for 0 to 5 seconds")

    try:
        if args.command == "drills":
            if hasattr(sys.stdout, "reconfigure"):  # A redirected Windows console may not know the rupee sign.
                sys.stdout.reconfigure(errors="replace")
            result = run_drills(show(args.pause))
            save(result, args.out)
            print(f"\n{result['passed']} of {result['total']} passed. Dhan was simulated, and no order left this computer.")
            return 0 if result["passed"] == result["total"] else 1
        if args.command == "telemetry":
            payload = read_candles(args.db, args.candles) if args.candles else read_telemetry(args.db)
            print(json.dumps(payload, allow_nan=False))
            return 0
        if args.command == "momentum-status":
            print(json.dumps(read_momentum(args.db), allow_nan=False))
            return 0
        if args.command == "momentum-correct":
            if not args.db.is_file():
                parser.exit(CONFIG_ERROR, "No momentum account exists at this path.\n")
            try:
                with closing(Store(args.db)) as store:
                    account = Account(store.load())
                    account.correct(args.symbol, args.shares, args.cash, args.note)
                    store.commit(account)
            except ValueError as exc:  # Also raised while the bot holds the account.
                parser.exit(CONFIG_ERROR, f"{exc}\n")
            print("The correction is saved.")
            return 0
        if args.command in ("halt", "resume"):
            if not args.db.is_file():
                parser.exit(CONFIG_ERROR, "No paper account exists at this path.\n")
            if args.command == "halt":
                stop_file(args.db).touch()
                print("New entries are stopped. A running bot cancels waiting orders within seconds. Exits still run.")
            else:
                stop_file(args.db).unlink(missing_ok=True)
                print("New entries are allowed again.")
            return 0
        config = LivePaperConfig.load(args.config)
        calendar = config.calendar.build() if config.calendar else NseCalendar()
        if args.command == "instruments":
            result = fetch_and_check(config.security_ids)
            print(json.dumps(result))
            return CONFIG_ERROR if result["problems"] else 0
        if args.command == "readiness":
            records = args.db.resolve().parent / "paper_records"
            snapshot = read_telemetry(args.db) if args.db.is_file() else None
            result = describe(assess(snapshot, records, load_drill(records / "broker_drill.json"), calendar, utc_now()))
            print(json.dumps(result, indent=2))
            return 1  # Nothing is ready for real money until real order sending exists.
        stop = Event()
        if args.command in ("run", "alerts", "supervise", "replay", "momentum"):
            signal.signal(signal.SIGINT, lambda *_: stop.set())
            signal.signal(signal.SIGTERM, lambda *_: stop.set())
        if getattr(args, "stop_on_eof", False):
            stop_on_eof(stop)
        if args.command == "supervise":
            client_id, token = os.getenv("DHAN_CLIENT_ID", ""), os.getenv("DHAN_ACCESS_TOKEN", "")
            DhanMarketDataProvider(config.security_ids, client_id=client_id, access_token=token)  # Refuses blank values.
            Supervisor(args.config, args.db, args.log, calendar, client_id, token, momentum_db=args.momentum_db).run(stop)
            return 0
        if args.command == "momentum":
            DhanMarketDataProvider(config.security_ids)  # Refuses blank credentials.
            with closing(Store(args.db)) as store:
                Runner(
                    store, calendar,
                    lambda ids: DhanMarketDataProvider(ids, history_requests_per_second=REQUESTS_PER_SECOND),
                    main_stop=args.main_db, records=args.db.resolve().parent / "paper_records",
                ).run(stop)
            return 0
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
    except (ReplayError, RecordedAccountError, SupervisorStopped) as exc:
        parser.exit(CONFIG_ERROR, f"{exc}\n")
    except MarketDataError as exc:
        parser.exit(CONFIG_ERROR, f"Dhan data check failed: {exc}\n")
    except InstrumentListError as exc:
        parser.exit(3, f"{exc}\n")
    except sqlite3.OperationalError:  # A busy or full disk can recover, so the supervisor may try again.
        parser.exit(1, "The paper account database is not usable right now.\n")
    except (OSError, ValueError, sqlite3.Error) as exc:
        # Configuration validation may echo rejected input, including misplaced credentials. The type alone is safe.
        parser.exit(CONFIG_ERROR, f"Unable to open or validate a local file, configuration or database ({type(exc).__name__}).\n")


if __name__ == "__main__":
    raise SystemExit(main())
