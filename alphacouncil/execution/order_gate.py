"""Last checks on an order before it leaves for the broker.

The engine's own risk rules decide what to buy. This gate assumes that they, or the program, went wrong: it stops
an order that is too large, priced too far from the market, repeated too often, or sent after the stop sign.
Anything it cannot check is refused.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from math import isfinite
import re

from alphacouncil.live.calendar import IST

# Dhan's documented limits for order requests.
DHAN_ORDERS_PER_SECOND = 10
DHAN_ORDERS_PER_DAY = 7_000


def _rupees(value: float) -> str:
    """Whole rupees with Indian digit groups, such as ₹15,00,000."""
    digits = f"{value:.0f}"
    head, tail = digits[:-3], digits[-3:]
    return "₹" + ",".join([*re.findall(r"\d{1,2}(?=(?:\d{2})*$)", head), tail])


@dataclass(frozen=True)
class GateLimits:
    max_order_value: float  # Rupees.
    max_price_gap: float = 0.03  # How far past the last price a buy may bid or a sale may ask below it.
    max_price_age: timedelta = timedelta(seconds=30)
    max_per_second: int = 5
    max_per_day: int = 50
    max_same_per_day: int = 3  # Orders in one stock, on one side.
    max_day_value: float | None = None  # Rupees of purchases sent in one day. Five full orders when not set.

    def __post_init__(self) -> None:
        if not (isfinite(self.max_order_value) and self.max_order_value > 0 and 0 < self.max_price_gap < 1):
            raise ValueError("Gate limits must be positive")
        if not (isfinite(self.day_value) and self.day_value > 0):
            raise ValueError("Gate limits must be positive")
        if not 0 < self.max_per_second <= DHAN_ORDERS_PER_SECOND or not 0 < self.max_per_day <= DHAN_ORDERS_PER_DAY:
            raise ValueError("Gate limits must stay within Dhan's own limits")

    @property
    def day_value(self) -> float:
        return 5 * self.max_order_value if self.max_day_value is None else self.max_day_value


@dataclass(frozen=True)
class LastPrice:
    price: float
    at: datetime


@dataclass(frozen=True)
class Sent:
    """An order that already went out, from the saved journal, so a restart does not reset the counts."""

    at: datetime
    security_id: str
    side: str
    value: float


class OrderGate:
    def __init__(
        self, limits: GateLimits, last_price: Callable[[int], LastPrice | None], stopped: Callable[[], bool],
    ):
        self.limits = limits
        self._last_price = last_price
        self._stopped = stopped

    def refusals(self, request: dict, sent: Sequence[Sent], now: datetime) -> list[str]:
        """Every reason to refuse this order. An empty list means that it may go out."""
        limits, side, security = self.limits, request["transactionType"], request["securityId"]
        found = []
        if side == "BUY" and self._stopped():  # A sale reduces risk, so the stop sign does not block it.
            found.append("The stop sign is set, so no purchase may go out")
        value = request["quantity"] * request["price"]
        # A share that gained is worth more than it cost, and the size limit must not trap it in the account.
        largest = limits.max_order_value * (1 if side == "BUY" else 2)
        if not value <= largest:
            found.append(f"The order is worth {_rupees(value)}, above the limit of {_rupees(largest)}")

        last = self._last_price(int(security))
        if last is None or not (isfinite(last.price) and last.price > 0):
            found.append("There is no market price to compare the order with")
        elif not timedelta(seconds=-2) <= now - last.at <= limits.max_price_age:
            found.append("The market price is too old to compare the order with")
        else:
            gap = (request["price"] / last.price - 1) * (1 if side == "BUY" else -1)
            if not gap <= limits.max_price_gap:
                found.append(f"The price is {gap:.1%} worse than the market, above the limit of {limits.max_price_gap:.0%}")

        # Compare whole days in India, where the broker counts them.
        today = [order for order in sent if order.at.astimezone(IST).date() == now.astimezone(IST).date()]
        spent = value + sum(order.value for order in today if order.side == "BUY")
        if side == "BUY" and not spent <= limits.day_value:
            found.append(f"Purchases today would reach {_rupees(spent)}, above the limit of {_rupees(limits.day_value)}")
        if sum(now - order.at < timedelta(seconds=1) for order in today) >= limits.max_per_second:
            found.append(f"{limits.max_per_second} orders already went out in the last second")
        if len(today) >= limits.max_per_day:
            found.append(f"{limits.max_per_day} orders already went out today")
        if sum(order.security_id == security and order.side == side for order in today) >= limits.max_same_per_day:
            found.append(f"{limits.max_same_per_day} orders already went out today for this stock and side")
        return found
