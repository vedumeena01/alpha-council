"""Prove the order path against Dhan's sandbox, with no money involved.

It sends two one-share orders to Dhan's test environment, cancels one, and saves what happened to a file.
"""

import argparse
from collections.abc import Callable
from contextlib import closing
from datetime import datetime, timezone
from getpass import getpass
import json
import os
from pathlib import Path
import sqlite3
import sys
from time import sleep

from alphacouncil.execution.broker_book import Broker, BrokerBook
from alphacouncil.execution.dhan_orders import SANDBOX_URL, BrokerError, SandboxBroker, limit_request
from alphacouncil.execution.order_gate import GateLimits, LastPrice, OrderGate
from alphacouncil.live.calendar import IST
from alphacouncil.live.config import LivePaperConfig


def drill(
    broker: Broker, client_id: str, journal: Path, security_id: int, price: float, *,
    wait: Callable[[float], None] = sleep, now: datetime | None = None,
) -> dict:
    now = now or datetime.now(timezone.utc)
    steps: list[dict] = []
    stamp = f"{now.astimezone(IST):%y%m%d%H%M%S}"

    def step(name: str, ok: bool, detail: str) -> bool:
        steps.append({"step": name, "ok": ok, "detail": detail})
        return ok

    def settle(key: str) -> str:
        """Read the book until the order ends, for up to 30 seconds."""
        for _ in range(15):
            book.sync()
            if book.order(key).status in ("TRADED", "CANCELLED", "REJECTED", "EXPIRED"):
                break
            wait(2)
        return book.order(key).status

    # The operator typed today's price, and each order is for one share.
    gate = OrderGate(GateLimits(max_order_value=price * 1.05), lambda _: LastPrice(price, datetime.now(timezone.utc)), lambda: False)
    with closing(BrokerBook(journal, broker, gate)) as book:
        try:
            before = book.sync()
            if step("Read orders, holdings and positions", not before, "; ".join(before) or "The sandbox account matches the journal"):
                resting = limit_request(f"ACD-{stamp}-1", "BUY", security_id, client_id, 1, price * 0.97)
                order = book.place(resting)
                if step("Send an order below the market", order.order_id is not None, order.reason or "Dhan returned an order id"):
                    book.sync()
                    book.place(resting)
                    copies = sum(row.get("correlationId") == resting["correlationId"] for row in broker.orders())
                    step("A repeated send creates no second order", copies == 1, f"The order book shows it {copies} time(s)")
                    try:
                        book.cancel(resting["correlationId"])
                    except BrokerError as exc:
                        steps.append({"step": "Ask for a cancellation", "ok": False, "detail": str(exc)})
                    ended = settle(resting["correlationId"])
                    step("Cancel the order", ended == "CANCELLED", f"Final status {ended}")
                buying = limit_request(f"ACD-{stamp}-2", "BUY", security_id, client_id, 1, price * 1.01)
                order = book.place(buying)
                if step("Send an order above the market", order.order_id is not None, order.reason or "Dhan returned an order id"):
                    ended = settle(buying["correlationId"])
                    filled = book.order(buying["correlationId"])
                    step("Receive the fill", ended == "TRADED", f"Final status {ended}, {filled.filled} share at {filled.average_price}")
            after = book.sync()
            step("Share counts match at the end", not after, "; ".join(after) or "The engine and the sandbox agree")
        except BrokerError as exc:
            step("Finish without a broker error", False, str(exc))
    return {
        "environment": SANDBOX_URL, "at": now.isoformat(), "real_money": False,
        "passed": all(row["ok"] for row in steps), "steps": steps,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True, help="The paper account config, for the security id")
    parser.add_argument("--symbol", required=True)
    parser.add_argument("--price", type=float, required=True, help="Today's market price of the stock")
    parser.add_argument("--out", type=Path, default=Path("paper_records/broker_drill.json"))
    args = parser.parse_args()
    if not 1 <= args.price <= 1_000_000:
        parser.error("Give the stock's market price in rupees")
    try:
        ids = LivePaperConfig.load(args.config).security_ids
        if args.symbol not in ids:
            parser.error(f"Choose one of: {', '.join(ids)}")
        client_id, token = os.getenv("DHAN_SANDBOX_CLIENT_ID"), os.getenv("DHAN_SANDBOX_TOKEN")
        if not (client_id and token):
            print("Use the SANDBOX client ID and token from Dhan Cloud, not the ones of your real account.")
            client_id, token = input("Sandbox client ID: ").strip(), getpass("Sandbox token (hidden): ").strip()
        broker = SandboxBroker(client_id, token)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        result = drill(broker, client_id, args.out.with_suffix(".sqlite3"), ids[args.symbol], args.price)
        args.out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    except BrokerError as exc:
        parser.exit(2, f"{exc}\n")
    except (OSError, ValueError, sqlite3.Error):
        parser.exit(2, "Unable to read the config or write the result.\n")
    for row in result["steps"]:
        print(f"{'PASS' if row['ok'] else 'FAIL'}  {row['step']}: {row['detail']}")
    print(f"Saved to {args.out}")
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
