import os
import time
import uuid
import json
import hmac
import hashlib
import httpx

from app.surge import assess_surge

BASE_URL = os.getenv("BASE_URL", "http://api:8000")
SECRET = os.environ["PAYMENT_WEBHOOK_SECRET"]

client = httpx.Client(base_url=BASE_URL, timeout=15)

LAT = 22.5726
LNG = 88.3639


# Verify the independent surge policy
assert assess_surge(5, 10).surge_active is False
assert assess_surge(20, 10).surge_active is True
assert assess_surge(5, 0).search_radius_km == 8
assert assess_surge(1, 2, 20).surge_active is True

print("PASS: Surge policy decisions verified")


def auth(actor):
    return {"Authorization": f"Bearer {actor['token']}"}


# Create three riders with capacity one
response = client.post("/api/eval/actors", json={
    "riders": 3,
    "restaurants": 1,
    "customers": 1,
    "near": {"lat": LAT, "lng": LNG},
    "rider_capacity": 1
})
response.raise_for_status()

actors = response.json()

rider_a, rider_b, rider_c = actors["riders"]
restaurant = actors["restaurants"][0]
customer = actors["customers"][0]

riders = [rider_a, rider_b, rider_c]


# Position riders at different distances
def ping_riders():

    for rider, offset in [
        (rider_a, 0.001),
        (rider_b, 0.055),
        (rider_c, 0.090)
    ]:

        response = client.post(
            f"/api/riders/{rider['id']}/location",
            headers=auth(rider),
            json={
                "lat": LAT + offset,
                "lng": LNG
            }
        )

        response.raise_for_status()


# Create and prepare a paid order
def create_ready_order():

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
            "delivery_lat": LAT + 0.02,
            "delivery_lng": LNG + 0.02
        }
    )
    response.raise_for_status()

    order_id = response.json()["id"]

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

    for status in ["ACCEPTED", "READY"]:

        response = client.post(
            f"/api/orders/{order_id}/status",
            headers=auth(restaurant),
            json={"status": status}
        )
        response.raise_for_status()

    return order_id


# Check all riders for a particular order's offer
def find_offer(order_id):

    for rider in riders:

        response = client.get(
            f"/api/riders/{rider['id']}/offers",
            headers=auth(rider)
        )
        response.raise_for_status()

        for offer in response.json()["offers"]:

            if offer["order_id"] == order_id:
                return rider, offer["offer_id"]

    return None


def wait_for_offer(order_id, expected_rider):

    deadline = time.monotonic() + 30
    next_ping = 0

    while time.monotonic() < deadline:

        if time.monotonic() >= next_ping:
            ping_riders()
            next_ping = time.monotonic() + 5

        result = find_offer(order_id)

        if result:

            rider, offer_id = result

            assert rider["id"] == expected_rider["id"], \
                "Incorrect rider selected"

            return offer_id

        time.sleep(1)

    raise AssertionError("Expected offer not received")


def accept(rider, offer_id):

    response = client.post(
        f"/api/riders/{rider['id']}/offers/{offer_id}/accept",
        headers=auth(rider)
    )
    response.raise_for_status()


def complete_delivery(rider, order_id):

    for status in ["PICKED_UP", "DELIVERED"]:

        response = client.post(
            f"/api/orders/{order_id}/status",
            headers=auth(rider),
            json={"status": status}
        )
        response.raise_for_status()


ping_riders()

# TEST 1: Normal search prefers nearest rider
order_a = create_ready_order()

offer_a = wait_for_offer(order_a, rider_a)
accept(rider_a, offer_a)

print("PASS: Normal dispatch selected nearest rider")


# TEST 2: Rider A is full, so surge search expands
order_b = create_ready_order()

offer_b = wait_for_offer(order_b, rider_b)
accept(rider_b, offer_b)

print("PASS: Surge activated expanded search")
print("PASS: Rider outside 5 km but within 8 km assigned")


# TEST 3: Both eligible riders are full
order_c = create_ready_order()

deadline = time.monotonic() + 6

while time.monotonic() < deadline:

    assert find_offer(order_c) is None, \
        "An ineligible rider received an offer"

    time.sleep(1)

print("PASS: Maximum surge radius respected")
print("PASS: Rider capacity respected during surge")


# TEST 4: Release capacity
complete_delivery(rider_a, order_a)

offer_c = wait_for_offer(order_c, rider_a)
accept(rider_a, offer_c)

print("PASS: Waiting order assigned when capacity returned")


# Finish remaining deliveries
complete_delivery(rider_b, order_b)
complete_delivery(rider_a, order_c)

print("PASS: All deliveries completed")

print("\nALL SURGE DISPATCH TESTS PASSED")

client.close()