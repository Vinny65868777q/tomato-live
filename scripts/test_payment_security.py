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

# Create fresh test actors
response = client.post("/api/eval/actors", json={
    "riders": 1,
    "restaurants": 1,
    "customers": 1,
    "near": {"lat": 28.6139, "lng": 77.2090},
    "rider_capacity": 2
})
response.raise_for_status()

actors = response.json()
customer = actors["customers"][0]
restaurant = actors["restaurants"][0]

auth = {
    "Authorization": f"Bearer {customer['token']}"
}

# Create a fresh unpaid order
response = client.post(
    "/api/orders",
    headers={
        **auth,
        "Idempotency-Key": str(uuid.uuid4())
    },
    json={
        "restaurant_id": restaurant["id"],
        "total": 500,
        "pickup_lat": 28.6139,
        "pickup_lng": 77.2090,
        "delivery_lat": 28.6300,
        "delivery_lng": 77.2200
    }
)
response.raise_for_status()

order_id = response.json()["id"]

# Construct a payment event
def create_event():
    return json.dumps({
        "id": str(uuid.uuid4()),
        "type": "payment.succeeded",
        "data": {
            "order_id": order_id,
            "amount": 500
        }
    }).encode()


# Generate a valid webhook signature
def sign(body, timestamp):
    return hmac.new(
        SECRET.encode(),
        str(timestamp).encode() + b"." + body,
        hashlib.sha256
    ).hexdigest()


# Send webhook to the backend
def send(body, timestamp, signature):
    return client.post(
        "/api/payments/webhook",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Signature": (
                f"t={timestamp},v1={signature}"
            )
        }
    )


# Retrieve actual payment status
def is_paid():
    response = client.get(
        f"/api/orders/{order_id}",
        headers=auth
    )
    response.raise_for_status()
    return response.json()["paid"]


body = create_event()
now = int(time.time())

# Test 1: Forged signature
response = send(body, now, "0" * 64)

assert response.status_code == 401, response.text
assert is_paid() is False
print("PASS: Forged signature rejected")

# Test 2: Expired but correctly signed webhook
old_timestamp = now - 600

response = send(
    body,
    old_timestamp,
    sign(body, old_timestamp)
)

assert response.status_code in [400, 401, 403], response.text
assert is_paid() is False
print("PASS: Expired webhook rejected")

# Test 3: Genuine payment
timestamp = int(time.time())
signature = sign(body, timestamp)

response = send(body, timestamp, signature)

assert response.status_code == 200, response.text
assert is_paid() is True
print("PASS: Genuine payment accepted")

# Test 4: Replay the exact same signed request
response = send(body, timestamp, signature)

assert response.status_code == 409, response.text
assert is_paid() is True
print("PASS: Exact webhook replay rejected")

# Test 5: New event for already-paid order
new_body = create_event()
new_timestamp = int(time.time())

response = send(
    new_body,
    new_timestamp,
    sign(new_body, new_timestamp)
)

assert response.status_code == 409, response.text
assert is_paid() is True
print("PASS: Duplicate payment rejected")

print("ALL PAYMENT SECURITY TESTS PASSED")

client.close()

#Imagine a genuine payment provider sends a valid payment confirmation.
#Someone captures that message and sends it again, hoping our backend will process the payment twice. This is called a replay attack.
#Our test verifies that even a correctly signed message cannot be processed again or accepted after its permitted time window.
#We also check the actual order's payment status after each attempt to ensure rejected requests never accidentally mark an unpaid order as paid.