import os
import time
import json
import uuid
import hmac
import hashlib
import subprocess
from urllib.request import Request, urlopen

BASE_URL = "http://localhost:8000"

SECRET = os.getenv(
    "PAYMENT_WEBHOOK_SECRET",
    "whsec_aiopen_r2_test"
)


# Send HTTP requests to our backend
def request(method, path, data=None, token=None,
            headers=None, raw=None):

    headers = dict(headers or {})

    if token:
        headers["Authorization"] = f"Bearer {token}"

    if data is not None:
        raw = json.dumps(data).encode()

    if raw is not None:
        headers["Content-Type"] = "application/json"

    req = Request(
        BASE_URL + path,
        data=raw,
        headers=headers,
        method=method
    )

    with urlopen(req, timeout=15) as response:
        return json.loads(response.read())


# Start both dispatch workers
def start_workers():
    subprocess.run([
        "docker", "compose", "up", "-d",
        "--scale", "worker=2", "worker"
    ], check=True)


try:
    # Simulate dispatch worker unavailability
    subprocess.run([
        "docker", "compose", "stop", "worker"
    ], check=True)

    print("Dispatch workers stopped")

    # Create fresh evaluation actors
    actors = request("POST", "/api/eval/actors", {
        "riders": 1,
        "restaurants": 1,
        "customers": 1,
        "near": {
            "lat": 19.0760,
            "lng": 72.8777
        },
        "rider_capacity": 2
    })

    rider = actors["riders"][0]
    customer = actors["customers"][0]
    restaurant = actors["restaurants"][0]

    # Create an order while workers are unavailable
    order = request(
        "POST", "/api/orders",
        data={
            "restaurant_id": restaurant["id"],
            "total": 500,
            "pickup_lat": 19.0760,
            "pickup_lng": 72.8777,
            "delivery_lat": 19.0850,
            "delivery_lng": 72.8890
        },
        token=customer["token"],
        headers={
            "Idempotency-Key": str(uuid.uuid4())
        }
    )

    order_id = order["id"]

    # Complete mock payment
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

    request(
        "POST", "/api/payments/webhook",
        raw=body,
        headers={
            "X-Signature":
                f"t={timestamp},v1={signature}"
        }
    )

    # Mark order READY with no workers running
    for status in ["ACCEPTED", "READY"]:
        request(
            "POST",
            f"/api/orders/{order_id}/status",
            data={"status": status},
            token=restaurant["token"]
        )

    time.sleep(3)

    order = request(
        "GET",
        f"/api/orders/{order_id}",
        token=customer["token"]
    )

    assert order["status"] == "READY"
    assert order["rider_id"] is None

    print("PASS: Order preserved during worker outage")

    # Bring the rider online
    def ping_rider():
        request(
            "POST",
            f"/api/riders/{rider['id']}/location",
            data={
                "lat": 19.0761,
                "lng": 72.8778
            },
            token=rider["token"]
        )

    ping_rider()

    # Restore the dispatch workers
    start_workers()

    print("Dispatch workers restarted")

    # Wait for the recovered job to produce an offer
    deadline = time.monotonic() + 30
    offer_id = None

    while time.monotonic() < deadline:

        ping_rider()

        result = request(
            "GET",
            f"/api/riders/{rider['id']}/offers",
            token=rider["token"]
        )

        for offer in result["offers"]:
            if offer["order_id"] == order_id:
                offer_id = offer["offer_id"]
                break

        if offer_id:
            break

        time.sleep(5)

    assert offer_id is not None, "Job recovery failed"

    print("PASS: Pending dispatch job recovered")

    # Accept the recovered offer
    request(
        "POST",
        f"/api/riders/{rider['id']}/offers/{offer_id}/accept",
        token=rider["token"]
    )

    order = request(
        "GET",
        f"/api/orders/{order_id}",
        token=customer["token"]
    )

    assert order["rider_id"] == rider["id"]

    print("PASS: Order successfully assigned after restart")

    # Complete delivery
    for status in ["PICKED_UP", "DELIVERED"]:
        request(
            "POST",
            f"/api/orders/{order_id}/status",
            data={"status": status},
            token=rider["token"]
        )

    print("PASS: Delivery completed")
    print("ALL WORKER RECOVERY TESTS PASSED")

finally:
    # Ensure workers are restored even if a test fails
    start_workers()