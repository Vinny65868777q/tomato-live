from types import SimpleNamespace
from app.batching import build_batch_plan


# Create a lightweight test order without using the database
def make_order(
    order_id,
    delivery_lat,
    delivery_lng,
    restaurant_id="restaurant-1",
    pickup_lat=0.0,
    pickup_lng=0.0
):
    return SimpleNamespace(
        id=order_id,
        restaurant_id=restaurant_id,
        pickup_lat=pickup_lat,
        pickup_lng=pickup_lng,
        delivery_lat=delivery_lat,
        delivery_lng=delivery_lng
    )


# TEST 1: Orders travelling in the same direction
order_a = make_order("A", 0.0, 0.027)
order_b = make_order("B", 0.0, 0.036)

plan = build_batch_plan(order_a, order_b)

assert plan is not None
assert plan.distance_saved_km > 0
assert plan.delivery_sequence == ("A", "B")

print("PASS: Compatible orders batched")
print(
    f"Separate distance: "
    f"{plan.separate_distance_km:.2f} km"
)
print(
    f"Batched distance: "
    f"{plan.batched_distance_km:.2f} km"
)
print(
    f"Distance saved: "
    f"{plan.distance_saved_km:.2f} km"
)

saving_percent = (
    plan.distance_saved_km
    / plan.separate_distance_km
) * 100

print(f"Distance reduction: {saving_percent:.2f}%")


# TEST 2: Opposite delivery directions
order_c = make_order("C", 0.0, -0.036)

assert build_batch_plan(order_a, order_c) is None

print("PASS: Opposite routes rejected")


# TEST 3: Different restaurants
order_d = make_order(
    "D",
    0.0,
    0.036,
    restaurant_id="restaurant-2"
)

assert build_batch_plan(order_a, order_d) is None

print("PASS: Different restaurants rejected")


# TEST 4: Pickup locations too far apart
order_e = make_order(
    "E",
    0.0,
    0.036,
    pickup_lng=0.005
)

assert build_batch_plan(order_a, order_e) is None

print("PASS: Distant pickup rejected")


# TEST 5: Optimize delivery sequence
far_order = make_order("FAR", 0.0, 0.040)
near_order = make_order("NEAR", 0.0, 0.020)

plan = build_batch_plan(far_order, near_order)

assert plan is not None
assert plan.delivery_sequence == ("NEAR", "FAR")

print("PASS: Shortest delivery sequence selected")


# TEST 6: No meaningful distance savings
short_a = make_order("SHORT-A", 0.0, 0.0005)
short_b = make_order("SHORT-B", 0.0, 0.0006)

assert build_batch_plan(short_a, short_b) is None

print("PASS: Low-benefit batching rejected")

print("\nALL BATCHING ALGORITHM TESTS PASSED")