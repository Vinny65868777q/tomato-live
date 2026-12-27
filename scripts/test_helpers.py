import os
import time
import json
import hmac
import hashlib
from uuid import uuid4


# Application address inside the Docker network
BASE_URL = os.getenv(
    "TEST_BASE_URL",
    "http://api:8000"
)


def auth(token):
    return {
        "Authorization": f"Bearer {token}"
    }


async def create_ready_order(
    client,
    customer,
    restaurant,
    lat,
    lng
):

    # Create a unique order
    response = await client.post(
        "/api/orders",
        headers={
            **auth(customer["token"]),
            "Idempotency-Key": str(uuid4())
        },
        json={
            "restaurant_id": restaurant["id"],
            "total": 500,
            "pickup_lat": lat,
            "pickup_lng": lng,
            "delivery_lat": lat + 0.01,
            "delivery_lng": lng + 0.01
        }
    )

    response.raise_for_status()
    order_id = response.json()["id"]

    # Generate a genuine signed payment
    event = {
        "id": str(uuid4()),
        "type": "payment.succeeded",
        "data": {
            "order_id": order_id,
            "amount": 500
        }
    }

    raw_body = json.dumps(event).encode()
    timestamp = str(int(time.time()))

    signature = hmac.new(
        os.environ["PAYMENT_WEBHOOK_SECRET"].encode(),
        timestamp.encode() + b"." + raw_body,
        hashlib.sha256
    ).hexdigest()

    response = await client.post(
        "/api/payments/webhook",
        content=raw_body,
        headers={
            "Content-Type": "application/json",
            "X-Signature": f"t={timestamp},v1={signature}"
        }
    )

    response.raise_for_status()

    # Restaurant accepts and prepares the food
    for status in ("ACCEPTED", "READY"):

        response = await client.post(
            f"/api/orders/{order_id}/status",
            headers=auth(restaurant["token"]),
            json={"status": status}
        )

        response.raise_for_status()

    return order_id