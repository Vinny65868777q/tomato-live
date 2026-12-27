import math
from dataclasses import dataclass


# Configurable batching thresholds
MAX_PICKUP_DISTANCE_KM = 0.3
MAX_DETOUR_RATIO = 0.25
MIN_DETOUR_ALLOWANCE_KM = 0.5
MIN_SAVINGS_KM = 0.2


@dataclass(frozen=True)
class BatchPlan:
    delivery_sequence: tuple[str, str]
    separate_distance_km: float
    batched_distance_km: float
    distance_saved_km: float


# Calculate straight-line distance between two coordinates
def distance_km(lat1, lng1, lat2, lng2):

    lat1, lng1, lat2, lng2 = map(
        math.radians,
        [float(lat1), float(lng1),
         float(lat2), float(lng2)]
    )

    dlat = lat2 - lat1
    dlng = lng2 - lng1

    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(lat1)
        * math.cos(lat2)
        * math.sin(dlng / 2) ** 2
    )

    return 6371 * 2 * math.asin(
        math.sqrt(min(1.0, max(0.0, a)))
    )


# Determine whether two orders can share a delivery route
def build_batch_plan(first, second):

    # Do not batch orders from different restaurants initially
    if first.restaurant_id != second.restaurant_id:
        return None

    pickup_a = (first.pickup_lat, first.pickup_lng)
    pickup_b = (second.pickup_lat, second.pickup_lng)

    drop_a = (first.delivery_lat, first.delivery_lng)
    drop_b = (second.delivery_lat, second.delivery_lng)

    pickup_gap = distance_km(*pickup_a, *pickup_b)

    if pickup_gap > MAX_PICKUP_DISTANCE_KM:
        return None

    # Distance required when delivering separately
    direct_a = distance_km(*pickup_a, *drop_a)
    direct_b = distance_km(*pickup_b, *drop_b)

    separate_distance = direct_a + direct_b

    # Maximum acceptable additional travel for each order
    allowance_a = max(
        MIN_DETOUR_ALLOWANCE_KM,
        direct_a * MAX_DETOUR_RATIO
    )

    allowance_b = max(
        MIN_DETOUR_ALLOWANCE_KM,
        direct_b * MAX_DETOUR_RATIO
    )

    between_drops = distance_km(*drop_a, *drop_b)

    candidates = []

    # Route 1:
    # Pickup A -> Pickup B -> Deliver A -> Deliver B
    route_ab = (
        pickup_gap
        + distance_km(*pickup_b, *drop_a)
        + between_drops
    )

    extra_a = max(
        0,
        pickup_gap
        + distance_km(*pickup_b, *drop_a)
        - direct_a
    )

    extra_b = max(
        0,
        distance_km(*pickup_b, *drop_a)
        + between_drops - direct_b
    )

    if extra_a <= allowance_a and extra_b <= allowance_b:
        candidates.append((
            route_ab,
            (str(first.id), str(second.id))
        ))

    # Route 2:
    # Pickup A -> Pickup B -> Deliver B -> Deliver A
    route_ba = (
        pickup_gap
        + direct_b
        + between_drops
    )

    extra_a = max(0, route_ba - direct_a)
    extra_b = 0

    if extra_a <= allowance_a and extra_b <= allowance_b:
        candidates.append((
            route_ba,
            (str(second.id), str(first.id))
        ))

    # Neither delivery sequence is acceptable
    if not candidates:
        return None

    # Select the shortest compatible route
    best_distance, sequence = min(
        candidates,
        key=lambda item: item[0]
    )

    savings = separate_distance - best_distance

    # Reject batching if it does not produce meaningful savings
    if savings < MIN_SAVINGS_KM:
        return None

    return BatchPlan(
        delivery_sequence=sequence,
        separate_distance_km=separate_distance,
        batched_distance_km=best_distance,
        distance_saved_km=savings
    )


#We calculate the distance required if two orders are delivered separately. Then we calculate two possible combined routes:
#delivering Order A first or delivering Order B first. Our algorithm selects the shorter route, provided neither customer experiences
#an excessive detour and the combined route produces meaningful distance savings.

#This is a lightweight route optimization algorithm using Haversine distances. It estimates geographical route savings,
#not actual road-network distances.