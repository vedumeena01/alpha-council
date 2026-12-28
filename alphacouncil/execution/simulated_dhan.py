"""A stand-in for Dhan's order book, for tests and safety drills. It never uses the network."""

from alphacouncil.execution.dhan_orders import BrokerError, OrderStateUnknown, reconcile


class SimulatedDhan:
    """Keeps orders and shares the way Dhan documents them."""

    def __init__(self) -> None:
        self.book: list[dict] = []
        self.sent = 0
        self.held: dict[int, int] = {}
        self.failure: BaseException | None = None  # Raised once by the next send.
        self.delivers = True  # Whether an order whose answer is lost still arrives.

    def send(self, request: dict) -> str:
        self.sent += 1
        failure, self.failure = self.failure, None
        if isinstance(failure, BrokerError) and not isinstance(failure, OrderStateUnknown):
            raise failure
        if self.delivers:
            self.book.append({
                "orderId": str(len(self.book) + 1), "orderStatus": "PENDING", "filledQty": 0, "averageTradedPrice": 0.0,
                **{name: request[name] for name in ("correlationId", "securityId", "transactionType", "quantity", "price")},
            })
        if failure:
            raise failure
        return self.book[-1]["orderId"]

    def fill(self, index: int, filled: int, price: float, status: str) -> None:
        row = self.book[index]
        change = (filled - row["filledQty"]) * (1 if row["transactionType"] == "BUY" else -1)
        self.held[int(row["securityId"])] = self.held.get(int(row["securityId"]), 0) + change
        row.update(filledQty=filled, averageTradedPrice=price, orderStatus=status)

    def cancel(self, order_id: str) -> None:
        self.book[int(order_id) - 1]["orderStatus"] = "CANCELLED"

    def orders(self) -> list[dict]:
        return [dict(row) for row in self.book]

    def reconcile(self, expected: dict[int, int]) -> list[dict]:
        return reconcile(expected, [{"securityId": str(k), "totalQty": v} for k, v in self.held.items()], [])
