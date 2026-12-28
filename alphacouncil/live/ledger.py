"""Durable portfolio model and virtual execution against observed trades."""

from bisect import bisect_right
from dataclasses import replace
from datetime import date, datetime
from math import floor, sqrt

from pydantic import BaseModel, Field

from alphacouncil.execution.friction import IndianMarketFrictionModel
from alphacouncil.execution.paper_trader import PendingLimitOrder
from alphacouncil.live.config import LivePaperConfig
from alphacouncil.live.strategy import StrategyHistory
from alphacouncil.live.version import STRATEGY_VERSION
from alphacouncil.risk.kill_switch import IntradayKillSwitch
from alphacouncil.risk.pre_trade import PreTradeRiskEngine


class Quote(BaseModel):
    price: float
    trade_at: datetime
    received_at: datetime


class Order(BaseModel):
    order_id: int
    setup: PendingLimitOrder
    placed_at: datetime
    shares: int
    reserved_cash: float
    adv20: float
    daily_volatility: float
    strategy_version: str = "unrecorded"


class Position(BaseModel):
    order: Order
    shares: int
    entry_at: datetime
    entry_price: float
    entry_fee: float
    entry_slippage: float
    stop: float


class OrderResult(BaseModel):
    order: Order
    status: str
    timestamp: datetime
    filled_shares: int = 0


class Trade(BaseModel):
    position: Position
    exit_at: datetime
    exit_price: float
    exit_reason: str
    exit_fee: float
    exit_slippage: float
    gross_pnl: float
    net_pnl: float


class DailyEquity(BaseModel):
    """Account value at the latest valuation of a session."""

    session: date
    recorded_at: datetime
    equity: float
    cash: float
    exposure: float
    open_positions: int
    estimated: bool  # A held stock is paused, so its last known price was used.
    strategy_version: str


class RecordingInfo(BaseModel):
    """Marks an account that replays recorded prices instead of a live feed."""

    source: str
    price_path: str
    first_session: date
    last_session: date
    sessions: int
    sessions_done: int = 0
    finished: bool = False
    wall_heartbeat_at: datetime | None = None  # heartbeat_at follows the recorded clock.


class LiveState(BaseModel):
    cash: float
    peak_equity: float
    intraday_hwm: float
    monthly_hwm: float
    session: date | None = None
    session_halted: bool = False
    monthly_frozen: bool = False
    risk_action: str = "NONE"
    operator_stop: bool = False  # Set while the operator's stop file exists.
    orders: dict[str, Order] = Field(default_factory=dict)
    positions: dict[str, Position] = Field(default_factory=dict)
    quotes: dict[str, Quote] = Field(default_factory=dict)
    next_order_id: int = 1
    evaluated: set[str] = Field(default_factory=set)
    decisions: dict[str, str] = Field(default_factory=dict)  # What today's scan decided for each stock.
    recording: RecordingInfo | None = None
    paused: dict[str, str] = Field(default_factory=dict)  # Held stocks waiting for an operator check.
    paused_quotes: dict[str, Quote] = Field(default_factory=dict)  # Their last price on the day of the jump.
    skipped: dict[str, str] = Field(default_factory=dict)  # Stocks without entries this session.
    applied_actions: set[str] = Field(default_factory=set)
    strategy_version: str | None = None
    session_open: bool = False
    stopped: bool = False
    feed_status: str = "UNAVAILABLE"
    history_ready: bool = False
    history_as_of: date | None = None
    history_received_at: datetime | None = None
    last_strategy_evaluation_at: datetime | None = None
    heartbeat_at: datetime | None = None
    runtime_instance_id: str | None = None
    last_error: str | None = None


class PaperLedger:
    def __init__(self, config: LivePaperConfig):
        self.config = config
        self.friction = IndianMarketFrictionModel()
        self.risk = PreTradeRiskEngine()

    def fee(self, shares: int, price: float, *, buy: bool) -> float:
        costs = self.friction.compute_roundtrip_friction(
            shares, price if buy else 0, 0 if buy else price, annualized_vol=0, adv20=100,
        )
        return round(costs.total_friction_inr - (costs.dp_charges if buy else 0), 2)

    def cash_required(self, shares: int, price: float) -> float:
        if not shares:
            return 0.0
        return round(shares * price + self.fee(shares, price, buy=True) + self.friction.dp_charge_per_debit, 2)

    def valuation(self, state: LiveState) -> tuple[float, float]:
        exposure = 0.0
        exit_fees = 0.0
        for symbol, position in state.positions.items():
            price = state.quotes[symbol].price
            exposure += position.shares * price
            exit_fees += self.fee(position.shares, price, buy=False)
        return round(state.cash + exposure - exit_fees, 2), round(exposure, 2)

    def reserved(self, state: LiveState, *, exclude: str | None = None) -> float:
        return round(
            self.friction.dp_charge_per_debit * len(state.positions)
            + sum(order.reserved_cash for symbol, order in state.orders.items() if symbol != exclude), 2,
        )

    def update_risk(self, state: LiveState) -> None:
        equity, _ = self.valuation(state)
        kill_switch = IntradayKillSwitch()
        kill_switch.intraday_hwm = state.intraday_hwm
        kill_switch.monthly_hwm = state.monthly_hwm
        kill_switch.is_session_halted = state.session_halted
        kill_switch.is_strategy_frozen = state.monthly_frozen
        status = kill_switch.update_valuation(equity)
        state.intraday_hwm = kill_switch.intraday_hwm
        state.monthly_hwm = kill_switch.monthly_hwm
        state.session_halted = status.is_session_halted
        state.monthly_frozen = status.is_strategy_frozen
        state.risk_action = status.action_taken
        state.peak_equity = max(state.peak_equity, equity)

    def _capacity(self, state: LiveState, setup: PendingLimitOrder, shares: int, price: float) -> int:
        equity, gross = self.valuation(state)
        if equity <= 0 or not 0 < setup.stop_loss < price < setup.target_price:
            return 0
        sector = 0.0
        open_risk = 0.0
        for symbol, position in state.positions.items():
            mark = state.quotes[symbol].price
            open_risk += max(0.0, mark - position.stop) * position.shares
            if position.order.setup.sector == setup.sector:
                sector += mark * position.shares
        for symbol, order in state.orders.items():
            if symbol != setup.symbol:
                notional = order.shares * order.setup.limit_price
                gross += notional
                open_risk += order.shares * (order.setup.limit_price - order.setup.stop_loss)
                if order.setup.sector == setup.sector:
                    sector += notional
        cash = round(state.cash - self.reserved(state, exclude=setup.symbol), 2)
        allowed = min(shares, int(max(0.0, equity * self.config.max_exposure_pct - gross) / price))
        allowed = min(allowed, bisect_right(range(allowed + 1), cash, key=lambda n: self.cash_required(n, price)) - 1)
        approval = self.risk.validate_order(
            symbol=setup.symbol, proposed_quantity=allowed, entry_price=price, current_equity=equity,
            is_simulation_mode=True, current_sector_notional=sector,
            current_portfolio_open_risk_pct=open_risk / equity, stop_loss_price=setup.stop_loss,
        )
        return approval.adjusted_quantity if approval.is_approved else 0

    def stage(self, state: LiveState, setup: PendingLimitOrder, history: StrategyHistory, now: datetime) -> bool:
        """Place a virtual limit order if the risk limits leave room for at least one share."""
        shares = min(setup.shares, int(history.adv20 * self.friction.max_adv_participation))
        shares = self._capacity(state, setup, shares, setup.limit_price)
        if shares:
            state.orders[setup.symbol] = Order(
                order_id=state.next_order_id, setup=setup, placed_at=now, shares=shares,
                reserved_cash=self.cash_required(shares, setup.limit_price), adv20=history.adv20,
                daily_volatility=history.daily_volatility, strategy_version=STRATEGY_VERSION,
            )
            state.next_order_id += 1
        return shares > 0

    def finish(self, state: LiveState, symbol: str, status: str, now: datetime, shares: int = 0) -> OrderResult:
        return OrderResult(order=state.orders.pop(symbol), status=status, timestamp=now, filled_shares=shares)

    def adjust_position(self, state: LiveState, symbol: str, factor: float) -> None:
        """Apply a bonus or split. A fractional share is paid out at its cost."""
        position = state.positions[symbol]
        order, setup = position.order, position.order.setup
        shares = floor(position.shares * factor + 1e-9)
        entry_price = position.entry_price / factor
        cost = round(position.shares * position.entry_price, 2)
        state.cash = round(state.cash + cost - round(shares * entry_price, 2), 2)
        setup = replace(
            setup, limit_price=setup.limit_price / factor, stop_loss=setup.stop_loss / factor,
            target_price=setup.target_price / factor, shares=floor(setup.shares * factor + 1e-9),
        )
        state.positions[symbol] = position.model_copy(update={
            "order": order.model_copy(update={"setup": setup, "shares": shares, "adv20": order.adv20 * factor}),
            "shares": shares, "entry_price": entry_price, "stop": position.stop / factor,
        })

    def slip(self, order: Order, shares: int, observed: float) -> float:
        impact = self.friction.gamma_impact * order.daily_volatility * sqrt(shares / order.adv20)
        return observed * min(0.05, self.config.slippage_bps / 10_000 + impact)

    def fill(self, state: LiveState, symbol: str, quote: Quote) -> OrderResult | None:
        order = state.orders[symbol]
        # The last-trade timestamp has second precision. Demand a later venue second.
        if quote.trade_at <= order.placed_at:
            return None
        if quote.price <= order.setup.stop_loss:
            return self.finish(state, symbol, "STOP_INVALIDATION", quote.received_at)
        slip = self.slip(order, order.shares, quote.price)
        fill_price = quote.price + slip
        if fill_price > order.setup.limit_price:
            return None
        shares = self._capacity(state, order.setup, order.shares, fill_price)
        if not shares:
            return self.finish(state, symbol, "RISK_REJECTED", quote.received_at)
        fee = self.fee(shares, fill_price, buy=True)
        state.cash = round(state.cash - round(shares * fill_price, 2) - fee, 2)
        state.positions[symbol] = Position(
            order=order, shares=shares, entry_at=quote.trade_at, entry_price=fill_price,
            entry_fee=fee, entry_slippage=round(shares * slip, 2), stop=order.setup.stop_loss,
        )
        return self.finish(state, symbol, "FILLED", quote.received_at, shares)

    def exit(self, state: LiveState, symbol: str, quote: Quote) -> Trade | None:
        position = state.positions[symbol]
        if quote.trade_at <= position.entry_at:
            return None
        slip = self.slip(position.order, position.shares, quote.price)
        fill_price = quote.price - slip
        if quote.price <= position.stop:
            reason = "TRAILING_STOP_EXIT" if position.stop > position.order.setup.stop_loss else "STOP_LOSS_HIT"
        elif fill_price >= position.order.setup.target_price:
            reason = "TARGET_HIT"
        else:
            return None
        fee = self.fee(position.shares, fill_price, buy=False)
        proceeds = round(position.shares * fill_price, 2)
        gross_pnl = round(proceeds - round(position.shares * position.entry_price, 2), 2)
        state.cash = round(state.cash + proceeds - fee, 2)
        del state.positions[symbol]
        return Trade(
            position=position, exit_at=quote.trade_at, exit_price=fill_price, exit_reason=reason,
            exit_fee=fee, exit_slippage=round(position.shares * slip, 2), gross_pnl=gross_pnl,
            net_pnl=round(gross_pnl - position.entry_fee - fee, 2),
        )
