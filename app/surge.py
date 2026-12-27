import os
from dataclasses import dataclass


# Feature flag for surge-aware dispatch
ENABLE_SURGE_DISPATCH = (
    os.getenv("ENABLE_SURGE_DISPATCH", "false").lower()
    == "true"
)

# Initial configurable policy
NORMAL_RADIUS_KM = 5.0
SURGE_RADIUS_KM = 8.0
MAX_NORMAL_WAIT_SECONDS = 15


@dataclass(frozen=True)
class SurgeDecision:

    surge_active: bool
    demand_ratio: float | None
    search_radius_km: float
    reason: str


def assess_surge(
    waiting_orders: int,
    available_slots: int,
    wait_seconds: float = 0
):

    # Validate inputs
    if waiting_orders < 0 or available_slots < 0:
        raise ValueError("Demand and capacity cannot be negative")

    # No rider capacity available nearby
    if waiting_orders > 0 and available_slots == 0:

        return SurgeDecision(
            surge_active=True,
            demand_ratio=None,
            search_radius_km=SURGE_RADIUS_KM,
            reason="NO_LOCAL_CAPACITY"
        )

    # Calculate demand-to-capacity ratio
    ratio = (
        waiting_orders / available_slots
        if available_slots > 0
        else 0.0
    )

    # Demand exceeds available rider capacity
    if ratio > 1:

        return SurgeDecision(
            surge_active=True,
            demand_ratio=ratio,
            search_radius_km=SURGE_RADIUS_KM,
            reason="HIGH_LOCAL_DEMAND"
        )

    # Avoid keeping individual orders waiting unnecessarily
    if (
        waiting_orders > 0
        and wait_seconds >= MAX_NORMAL_WAIT_SECONDS
    ):

        return SurgeDecision(
            surge_active=True,
            demand_ratio=ratio,
            search_radius_km=SURGE_RADIUS_KM,
            reason="EXTENDED_ORDER_WAIT"
        )

    # Normal operating conditions
    return SurgeDecision(
        surge_active=False,
        demand_ratio=ratio,
        search_radius_km=NORMAL_RADIUS_KM,
        reason="NORMAL_DEMAND"
    )