from nautilus_trader.execution.madtrades_risk import ExecutionDecision
from nautilus_trader.execution.madtrades_risk import ExecutionGuardInput
from nautilus_trader.execution.madtrades_risk import build_bracket_order_plan
from nautilus_trader.execution.madtrades_risk import calculate_reward_to_risk
from nautilus_trader.execution.madtrades_risk import calculate_spread_pct
from nautilus_trader.execution.madtrades_risk import smart_route_split


def test_calculate_spread_pct():
    assert calculate_spread_pct(1.90, 2.10, 2.00) == 0.10


def test_calculate_reward_to_risk():
    assert calculate_reward_to_risk(2.00, 1.50, 3.00) == 2.0


def test_clean_setup_routes_live_with_bracket_plan():
    plan = build_bracket_order_plan(
        ExecutionGuardInput(
            entry_price=2.00,
            stop_price=1.50,
            target_price=3.00,
            bid_price=1.95,
            ask_price=2.05,
            mid_price=2.00,
            contracts=5,
            consensus_score=9.4,
            latency_ms=180,
            liquidity_score=0.95,
        ),
    )
    assert plan.decision == ExecutionDecision.ROUTE
    assert plan.contracts == 5
    assert plan.reward_to_risk == 2.0
    assert plan.spread_pct == 0.05
    assert plan.real_routing_pct > 0


def test_wide_spread_blocks_or_simulates():
    plan = build_bracket_order_plan(
        ExecutionGuardInput(
            entry_price=2.00,
            stop_price=1.50,
            target_price=3.00,
            bid_price=1.70,
            ask_price=2.30,
            mid_price=2.00,
            contracts=5,
            consensus_score=8.8,
            latency_ms=180,
            liquidity_score=0.80,
        ),
    )
    assert plan.decision in {ExecutionDecision.BLOCK, ExecutionDecision.SIMULATE}
    assert plan.real_routing_pct == 0.0
    assert any("spread" in reason for reason in plan.reasons)


def test_latency_penalty_reduces_smart_route_split():
    low_latency_real, _ = smart_route_split(9.5, 0.95, 100)
    high_latency_real, _ = smart_route_split(9.5, 0.95, 600)
    assert high_latency_real <= low_latency_real
