"""Describe one session of the engine, from prices to exits, for the dashboard."""

from collections import Counter

from alphacouncil.api.schemas import (
    ActivePositionItem, EngineDecision, EngineResponse, EngineStage, PendingOrderItem, RecordingStatus, TradeHistoryItem,
)
from alphacouncil.execution.entry_rules import MIN_ENTRY_SCORE, SECTOR_SUPPORT_BONUS

REASONS = {
    "ORDER_PLACED": "The zone scored enough and passed every risk check. A virtual limit order was placed.",
    "RISK_LIMIT": "The zone scored enough, but the risk limits left no room for one share.",
    "PRICE_BELOW_STOP": "The price is already under the planned stop, so the zone has failed.",
    "ORDER_WAITING": "An earlier limit order is still waiting for its price.",
    "IN_POSITION": "Already holding this stock.",
    "NO_SETUP": "No demand zone scored 6.5 or more.",
    "PAUSED": "Waiting for the operator to check a price gap or an ex-date.",
}
_ORDER = list(REASONS)


def _plan(price: float, item: ActivePositionItem | PendingOrderItem, stop: float) -> str:
    # A zone below the minimum was taken only because its sector is rising.
    bonus = f" plus {SECTOR_SUPPORT_BONUS:.0f} for a rising sector" if item.trade_score < MIN_ENTRY_SCORE else ""
    return (
        f"{item.shares} share{'' if item.shares == 1 else 's'} at ₹{price:,.2f}, stop ₹{stop:,.2f}, target ₹{item.target_price:,.2f}, "
        f"score {item.trade_score:.1f}/7{bonus}."
    )


def build_engine(
    tel: dict, holdings: list[ActivePositionItem], pending: list[PendingOrderItem], trades: list[TradeHistoryItem],
) -> EngineResponse:
    engine = tel["engine"]
    plans = {item.symbol: "Buy " + _plan(item.limit_price, item, item.stop_loss) for item in pending}
    plans |= {item.symbol: "Bought " + _plan(item.entry_price, item, item.current_stop_loss) for item in holdings}
    decisions = engine["decisions"]
    counts = Counter(decisions.values())
    symbols = len(tel["symbols"])
    paused = tel["paused_symbols"]
    scanned = sum(counts.values())
    placed, blocked = counts["ORDER_PLACED"], counts["RISK_LIMIT"]
    signals = placed + blocked + counts["PRICE_BELOW_STOP"]
    stopped = tel["risk"]["is_operator_stopped"]
    halted = stopped or tel["risk"]["is_session_halted"] or tel["risk"]["is_strategy_frozen"]
    wins = sum(trade.net_pnl_inr > 0 for trade in trades)
    fresh, ready = engine["fresh_symbols"], engine["history_symbols"]
    stages = [
        EngineStage(
            key="prices", label="Prices", value=f"{fresh}/{symbols}" if tel["session_open"] else "Closed",
            detail="stocks with a fresh price" if tel["session_open"] else "no market session right now",
            status="OK" if fresh and tel["session_open"] else "WAITING",
        ),
        EngineStage(
            key="history", label="History", value=f"{ready}/{symbols}",
            detail=f"daily candles up to {tel['history_as_of_session'] or 'not loaded'}",
            status="OK" if ready else "WAITING",
        ),
        EngineStage(
            key="scan", label="Scan", value=f"{scanned}/{symbols}", detail="stocks checked this session",
            status="OK" if scanned else "WAITING",
        ),
        EngineStage(
            key="signals", label="Signals", value=str(signals), detail="new zones that scored 6.5 or more",
            status="OK" if scanned else "WAITING",
        ),
        EngineStage(
            key="risk", label="Risk check", value="STOPPED" if stopped else "HALTED" if halted else f"{placed} passed",
            detail="stopped by the operator" if stopped else (
                tel["risk"]["action_taken"] if halted else f"{blocked} blocked by limits"),
            status="BLOCKED" if halted else ("OK" if scanned else "WAITING"),
        ),
        EngineStage(
            key="orders", label="Virtual orders", value=f"{len(pending)} waiting",
            detail=f"{len(holdings)} held, {engine['orders_filled']} filled so far",
            status="OK" if pending or holdings else "WAITING",
        ),
        EngineStage(
            key="exits", label="Exits", value=f"{len(trades)} closed",
            detail=f"{wins} with a profit, {len(trades) - wins} with a loss",
            status="OK" if trades else "WAITING",
        ),
    ]
    recording = tel["recording"]
    return EngineResponse(
        session=tel["current_session"],
        strategy_version=tel["strategy_version"],
        stages=stages,
        decisions=[
            EngineDecision(symbol=symbol, decision=decision, reason=(
                f"Paused: {paused[symbol]}" if decision == "PAUSED" and symbol in paused
                else plans.get(symbol, REASONS[decision])
            ))
            for symbol, decision in sorted(decisions.items(), key=lambda item: (_ORDER.index(item[1]), item[0]))
        ],
        recording=RecordingStatus(**{
            name: recording[name] for name in RecordingStatus.model_fields
        }) if recording else None,
    )
