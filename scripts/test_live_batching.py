import os
import time
import uuid
import json
import hmac
import hashlib
import httpx

BASE_URL = os.getenv("BASE_URL", "http://api:8000")
SECRET = os.environ["PAYMENT_WEBHOOK_SECRET"]

client = httpx.Client(base_url=BASE_URL, timeout=15)

# Synthetic test coordinates
LAT = 18.5204
LNG = 73.8567


def auth(actor):
    return {"Authorization": f"Bearer {actor['token']}"}


# Create fresh evaluation actors
response = client.post("/api/eval/actors", json={
    "riders": 2,
    "restaurants": 1,
    "customers": 1,
    "near": {"lat": LAT, "lng": LNG},
    "rider_capacity": 2
})
response.raise_for_status()

actors = response.json()

rider_a, rider_b = actors["riders"]
restaurant = actors["restaurants"][0]
customer = actors["customers"][0]


# Keep riders online at known distances from pickup
def ping_riders():

    for rider, offset in [
        (rider_a, 0.0001),
        (rider_b, 0.0100)
    ]:

        response = client.post(
            f"/api/riders/{rider['id']}/location",
            headers=auth(rider),
            json={
                "lat": LAT + offset,
                "lng": LNG + offset
            }
        )

        response.raise_for_status()


# Create, pay for and mark an order READY
def create_ready_order(delivery_lng):

    response = client.post(
        "/api/orders",
        headers={
            **auth(customer),
            "Idempotency-Key": str(uuid.uuid4())
        },
        json={
            "restaurant_id": restaurant["id"],
            "total": 500,
            "pickup_lat": LAT,
            "pickup_lng": LNG,
            "delivery_lat": LAT,
            "delivery_lng": delivery_lng
        }
    )
    response.raise_for_status()

    order_id = response.json()["id"]

    # Construct genuine mock payment
    body = json.dumps({
        "id": str(uuid.uuid4()),
        "type": "payment.succeeded",
        "data": {
            "order_id": order_id,
            "amount": 500
        }
    }).encode()

    timestamp = str(int(time.time()))

    signature = hmac.new(
        SECRET.encode(),
        timestamp.encode() + b"." + body,
        hashlib.sha256
    ).hexdigest()

    response = client.post(
        "/api/payments/webhook",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Signature":
                f"t={timestamp},v1={signature}"
        }
    )
    response.raise_for_status()

    # Restaurant accepts and prepares order
    for status in ["ACCEPTED", "READY"]:

        response = client.post(
            f"/api/orders/{order_id}/status",
            headers=auth(restaurant),
            json={"status": status}
        )
        response.raise_for_status()

    return order_id


# Find the rider receiving an offer
def wait_for_offer(order_id, expected_rider):

    deadline = time.monotonic() + 20
    next_ping = 0

    while time.monotonic() < deadline:

        if time.monotonic() >= next_ping:
            ping_riders()
            next_ping = time.monotonic() + 5

        for rider in [rider_a, rider_b]:

            response = client.get(
                f"/api/riders/{rider['id']}/offers",
                headers=auth(rider)
            )
            response.raise_for_status()

            for offer in response.json()["offers"]:

                if offer["order_id"] == order_id:

                    assert rider["id"] == expected_rider["id"], \
                        "Order offered to incorrect rider"

                    return offer["offer_id"]

        time.sleep(1)

    raise AssertionError("Expected offer was not received")


def accept_order(rider, offer_id):

    response = client.post(
        f"/api/riders/{rider['id']}/offers/{offer_id}/accept",
        headers=auth(rider)
    )
    response.raise_for_status()


def update_status(rider, order_id, status):

    response = client.post(
        f"/api/orders/{order_id}/status",
        headers=auth(rider),
        json={"status": status}
    )
    response.raise_for_status()


ping_riders()

# TEST 1: Assign first order to nearest rider
order_a = create_ready_order(LNG + 0.027)

offer_a = wait_for_offer(order_a, rider_a)
accept_order(rider_a, offer_a)

print("PASS: First order assigned to nearest rider")


# TEST 2: Reject incompatible batching
order_b = create_ready_order(LNG - 0.036)

offer_b = wait_for_offer(order_b, rider_b)
accept_order(rider_b, offer_b)

print("PASS: Incompatible order assigned to other rider")


# TEST 3: Batch compatible order
order_c = create_ready_order(LNG + 0.036)

offer_c = wait_for_offer(order_c, rider_a)
accept_order(rider_a, offer_c)

print("PASS: Compatible orders assigned to same rider")


# TEST 4: Retrieve optimized delivery route
response = client.get(
    f"/api/riders/{rider_a['id']}/route",
    headers=auth(rider_a)
)
response.raise_for_status()

route = response.json()

assert route["optimized"] is True
assert route["active_orders"] == 2
assert route["delivery_sequence"] == [order_a, order_c]

assert route["estimated_batch_savings"][
    "distance_saved_km"
] > 0

print("PASS: Optimized route returned")

print("\n===== ROUTE DETAILS =====")
print(json.dumps(route, indent=2))


# TEST 5: Prevent another rider accessing this route
response = client.get(
    f"/api/riders/{rider_a['id']}/route",
    headers=auth(rider_b)
)

assert response.status_code == 403

print("PASS: Unauthorized route access rejected")


# Complete both batched pickups
update_status(rider_a, order_a, "PICKED_UP")
update_status(rider_a, order_c, "PICKED_UP")

# Deliver in recommended sequence
for order_id in route["delivery_sequence"]:
    update_status(rider_a, order_id, "DELIVERED")


# Complete the separate delivery
update_status(rider_b, order_b, "PICKED_UP")
update_status(rider_b, order_b, "DELIVERED")


# TEST 6: Ensure route is cleared after delivery
response = client.get(
    f"/api/riders/{rider_a['id']}/route",
    headers=auth(rider_a)
)
response.raise_for_status()

assert response.json()["active_orders"] == 0

print("PASS: All deliveries completed")
print("PASS: Rider route cleared")

# TEST 7: Route becomes incompatible before acceptance

print("\n===== STALE ROUTE SAFETY TEST =====")

ping_riders()

# Assign first order to nearest rider
first_order = create_ready_order(LNG + 0.027)

first_offer = wait_for_offer(
    first_order,
    rider_a
)

accept_order(rider_a, first_offer)

print("PASS: First order assigned")

# Create a compatible second order
second_order = create_ready_order(LNG + 0.036)

second_offer = wait_for_offer(
    second_order,
    rider_a
)

print("PASS: Compatible second offer received")

# Change the first order's status before accepting second
update_status(
    rider_a,
    first_order,
    "PICKED_UP"
)

print("First order picked up before second acceptance")

# Attempt to accept the now unsuitable second offer
response = client.post(
    f"/api/riders/{rider_a['id']}/offers/{second_offer}/accept",
    headers=auth(rider_a)
)

assert response.status_code == 409, response.text

assert response.json()["detail"] == (
    "Offer rejected due to route incompatibility"
)

print("PASS: Stale route acceptance rejected")

# Verify that the order was not accidentally assigned
response = client.get(
    f"/api/orders/{second_order}",
    headers=auth(customer)
)
response.raise_for_status()

assert response.json()["rider_id"] is None

print("PASS: Rejected order remains unassigned")

# Verify immediate dispatch retry to the other rider
replacement_offer = wait_for_offer(
    second_order,
    rider_b
)

accept_order(
    rider_b,
    replacement_offer
)

print("PASS: Incompatible offer reassigned safely")

# Finish both deliveries
update_status(
    rider_a,
    first_order,
    "DELIVERED"
)

update_status(
    rider_b,
    second_order,
    "PICKED_UP"
)

update_status(
    rider_b,
    second_order,
    "DELIVERED"
)

print("PASS: Both deliveries completed")

print("\nALL LIVE BATCHING TESTS PASSED")

client.close()