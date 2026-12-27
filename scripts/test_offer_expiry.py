import os
import time
import json
import hmac
import hashlib
import uuid
import httpx

BASE_URL = os.getenv("BASE_URL", "http://api:8000")
SECRET = os.environ["PAYMENT_WEBHOOK_SECRET"]

client = httpx.Client(base_url=BASE_URL, timeout=15)


def auth(actor):
    return {"Authorization": f"Bearer {actor['token']}"}


# Create two riders, one restaurant and one customer
response = client.post("/api/eval/actors", json={
    "riders": 2,
    "restaurants": 1,
    "customers": 1,
    "near": {"lat": 12.9716, "lng": 77.5946},
    "rider_capacity": 2
})
response.raise_for_status()

actors = response.json()
rider_a, rider_b = actors["riders"]
restaurant = actors["restaurants"][0]
customer = actors["customers"][0]


# Keep both riders online at known locations
def ping_riders():
    for rider, lat, lng in [
        (rider_a, 12.9717, 77.5947),
        (rider_b, 12.9810, 77.6040)
    ]:
        response = client.post(
            f"/api/riders/{rider['id']}/location",
            headers=auth(rider),
            json={"lat": lat, "lng": lng}
        )
        response.raise_for_status()


ping_riders()

# Create an order
response = client.post(
    "/api/orders",
    headers={
        **auth(customer),
        "Idempotency-Key": str(uuid.uuid4())
    },
    json={
        "restaurant_id": restaurant["id"],
        "total": 500,
        "pickup_lat": 12.9716,
        "pickup_lng": 77.5946,
        "delivery_lat": 12.9900,
        "delivery_lng": 77.6100
    }
)
response.raise_for_status()
order_id = response.json()["id"]

# Generate and sign a genuine mock payment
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
        "X-Signature": f"t={timestamp},v1={signature}"
    }
)
response.raise_for_status()

# Restaurant accepts the order and marks it READY
for status in ["ACCEPTED", "READY"]:
    response = client.post(
        f"/api/orders/{order_id}/status",
        headers=auth(restaurant),
        json={"status": status}
    )
    response.raise_for_status()


# Poll for an offer while keeping riders online
def wait_for_offer(rider, timeout):
    deadline = time.monotonic() + timeout
    next_ping = 0

    while time.monotonic() < deadline:

        if time.monotonic() >= next_ping:
            ping_riders()
            next_ping = time.monotonic() + 5

        response = client.get(
            f"/api/riders/{rider['id']}/offers",
            headers=auth(rider)
        )
        response.raise_for_status()

        for offer in response.json()["offers"]:
            if offer["order_id"] == order_id:
                return offer["offer_id"]

        time.sleep(1)

    raise AssertionError("Expected offer was not received")


# Rider A should receive the first offer
offer_a = wait_for_offer(rider_a, 15)
print("PASS: Nearest rider received the first offer")

# Intentionally wait without accepting Rider A's offer
print("Waiting for the offer to expire...")

offer_b = wait_for_offer(rider_b, 45)
print("PASS: Order reoffered to Rider B")

# Attempt to accept the expired offer
response = client.post(
    f"/api/riders/{rider_a['id']}/offers/{offer_a}/accept",
    headers=auth(rider_a)
)

assert response.status_code == 409, response.text
print("PASS: Late acceptance rejected")

# Rider B accepts the valid offer
response = client.post(
    f"/api/riders/{rider_b['id']}/offers/{offer_b}/accept",
    headers=auth(rider_b)
)
response.raise_for_status()
print("PASS: Rider B accepted the offer")

# Verify the actual assigned rider
response = client.get(
    f"/api/orders/{order_id}",
    headers=auth(customer)
)
response.raise_for_status()

assert response.json()["rider_id"] == rider_b["id"]
print("PASS: Correct rider assigned")

# Complete delivery and release rider capacity
for status in ["PICKED_UP", "DELIVERED"]:
    response = client.post(
        f"/api/orders/{order_id}/status",
        headers=auth(rider_b),
        json={"status": status}
    )
    response.raise_for_status()

print("PASS: Delivery completed")
print("ALL OFFER EXPIRY TESTS PASSED")

client.close()

#We have written an automated test script that creates two riders and one order.
#The nearest rider, Rider A, receives the offer first, but we intentionally do not accept it for 30 seconds.
#Our dispatch worker should then expire the offer and send it to Rider B. The script checks whether Rider A is
#prevented from accepting the expired offer and whether Rider B can successfully accept and deliver the order.
#We are not changing the backend; we are verifying that our existing timeout and automatic reassignment logic works correctly
#without manual intervention.
