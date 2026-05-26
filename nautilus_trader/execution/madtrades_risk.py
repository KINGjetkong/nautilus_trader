# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2015-2026 Nautech Systems Pty Ltd. All rights reserved.
#  https://nautechsystems.io
#
#  Licensed under the GNU Lesser General Public License Version 3.0 (the "License");
#  You may not use this file except in compliance with the License.
#  You may obtain a copy of the License at https://www.gnu.org/licenses/lgpl-3.0.en.html
#
#  Unless required by applicable law or agreed to in writing, software
#  distributed under the License is distributed on an "AS IS" BASIS,
#  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
#  See the License for the specific language governing permissions and
#  limitations under the License.
# -------------------------------------------------------------------------------------------------
"""
MadTrades execution-risk helpers for short-duration options strategies.

The helpers in this module are deliberately pure Python and broker-agnostic.
They convert research-driven 0DTE execution takeaways into deterministic
pre-order checks that can be called by strategies, adapters, or live execution
engines before order creation.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from math import isfinite


class ExecutionDecision(str, Enum):
    """Order routing decision returned by the execution guard."""

    ROUTE = "ROUTE"
    SIMULATE = "SIMULATE"
    BLOCK = "BLOCK"


@dataclass(frozen=True)
class ExecutionGuardInput:
    """Inputs required to gate a 0DTE option order before routing."""

    entry_price: float
    stop_price: float
    target_price: float
    bid_price: float
    ask_price: float
    mid_price: float
    contracts: int
    consensus_score: float
    latency_ms: float
    liquidity_score: float
    max_spread_pct: float = 0.18
    max_latency_ms: float = 650.0
    min_consensus_score: float = 8.0
    min_reward_to_risk: float = 1.15


@dataclass(frozen=True)
class BracketOrderPlan:
    """Broker-neutral bracket order plan."""

    decision: ExecutionDecision
    entry_limit: float
    stop_price: float
    target_price: float
    contracts: int
    reward_to_risk: float
    spread_pct: float
    real_routing_pct: float
    paper_routing_pct: float
    reasons: tuple[str, ...]


def _bounded(value: float, low: float, high: float) -> float:
    if not isfinite(value):
        return low
    return max(low, min(high, value))


def calculate_spread_pct(bid_price: float, ask_price: float, mid_price: float | None = None) -> float:
    """Return bid/ask spread as a percentage of mid price."""

    if mid_price is None or mid_price <= 0:
        mid_price = (bid_price + ask_price) / 2
    if mid_price <= 0:
        return 1.0
    return max(0.0, (ask_price - bid_price) / mid_price)


def calculate_reward_to_risk(entry_price: float, stop_price: float, target_price: float) -> float:
    """Return option-premium reward/risk ratio for a bracket order."""

    risk = abs(entry_price - stop_price)
    reward = abs(target_price - entry_price)
    if risk <= 0:
        return 0.0
    return reward / risk


def smart_route_split(consensus_score: float, liquidity_score: float, latency_ms: float) -> tuple[float, float]:
    """Return real-vs-paper routing split for live shadow execution.

    High-confidence, liquid, low-latency setups route fully live. Borderline
    setups are partly or fully paper-routed, preserving observability without
    forcing capital into weak execution conditions.
    """

    score = _bounded(consensus_score, 0.0, 10.0)
    liquidity = _bounded(liquidity_score, 0.0, 1.0)
    latency_penalty = 0.0 if latency_ms <= 250 else min(0.35, (latency_ms - 250) / 1200)
    quality = _bounded((score / 10 * 0.65) + (liquidity * 0.35) - latency_penalty, 0.0, 1.0)

    if quality >= 0.90:
        return 1.0, 0.0
    if quality >= 0.80:
        return 0.75, 0.25
    if quality >= 0.70:
        return 0.50, 0.50
    if quality >= 0.60:
        return 0.25, 0.75
    return 0.0, 1.0


def build_bracket_order_plan(payload: ExecutionGuardInput) -> BracketOrderPlan:
    """Build a broker-neutral bracket plan with execution-quality guardrails."""

    reasons: list[str] = []
    spread_pct = calculate_spread_pct(payload.bid_price, payload.ask_price, payload.mid_price)
    reward_to_risk = calculate_reward_to_risk(
        payload.entry_price,
        payload.stop_price,
        payload.target_price,
    )

    if payload.contracts <= 0:
        reasons.append("blocked: no contracts requested")
    if payload.consensus_score < payload.min_consensus_score:
        reasons.append("blocked: consensus score below execution threshold")
    if payload.latency_ms > payload.max_latency_ms:
        reasons.append("blocked: latency above max threshold")
    if spread_pct > payload.max_spread_pct:
        reasons.append("blocked: spread above max threshold")
    if payload.liquidity_score < 0.35:
        reasons.append("blocked: liquidity score below hard floor")
    if reward_to_risk < payload.min_reward_to_risk:
        reasons.append("blocked: reward/risk below minimum")

    real_pct, paper_pct = smart_route_split(
        payload.consensus_score,
        payload.liquidity_score,
        payload.latency_ms,
    )

    decision = ExecutionDecision.BLOCK
    if not reasons:
        decision = ExecutionDecision.ROUTE if real_pct > 0 else ExecutionDecision.SIMULATE
    elif real_pct == 0 and payload.contracts > 0 and payload.consensus_score >= 7.0:
        # Preserve shadow-trading data for promising but non-routable setups.
        decision = ExecutionDecision.SIMULATE
        reasons.append("simulate only: failed one or more live routing gates")
        paper_pct = 1.0

    if decision != ExecutionDecision.ROUTE:
        real_pct = 0.0
        paper_pct = 1.0 if decision == ExecutionDecision.SIMULATE else 0.0

    return BracketOrderPlan(
        decision=decision,
        entry_limit=round(payload.entry_price, 4),
        stop_price=round(payload.stop_price, 4),
        target_price=round(payload.target_price, 4),
        contracts=payload.contracts if decision == ExecutionDecision.ROUTE else 0,
        reward_to_risk=round(reward_to_risk, 4),
        spread_pct=round(spread_pct, 6),
        real_routing_pct=real_pct,
        paper_routing_pct=paper_pct,
        reasons=tuple(reasons),
    )
