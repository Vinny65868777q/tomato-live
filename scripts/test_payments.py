import json
import hmac
import hashlib
import time
import sys

from uuid import uuid4
from urllib.request import Request, urlopen
from urllib.error import HTTPError


# Competition's mock payment secret
SECRET = "whsec_aiopen_r2_test"

URL = "http://localhost:8000/api/payments/webhook"

# Read order ID and amount from terminal arguments
order_id = sys.argv[1]
amount = float(sys.argv[2])

# Create the payment event
payload = {
    "id": str(uuid4()),
    "type": "payment.succeeded",
    "data": {
        "order_id": order_id,
        "amount": amount
    }
}

# Convert payment data into bytes
raw_body = json.dumps(payload).encode()

# Generate the Unix timestamp
timestamp = str(int(time.time()))

# Generate the payment signature
signature = hmac.new(
    SECRET.encode(),
    timestamp.encode() + b"." + raw_body,
    hashlib.sha256
).hexdigest()


def send_webhook(label, signature_value):

    request = Request(
        URL,
        data=raw_body,
        headers={
            "Content-Type": "application/json",
            "X-Signature": f"t={timestamp},v1={signature_value}"
        },
        method="POST"
    )

    print(f"\n--- {label} ---")

    try:
        with urlopen(request) as response:
            print("Status:", response.status)
            print(response.read().decode())

    except HTTPError as error:
        print("Status:", error.code)
        print(error.read().decode())


# Test 1: Forged webhook
send_webhook("Forged payment", "0" * 64)

# Test 2: Genuine webhook
send_webhook("Genuine payment", signature)

# Test 3: Replay the same genuine webhook
send_webhook("Duplicate payment", signature)