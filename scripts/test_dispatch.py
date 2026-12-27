import json
import time
import urllib.request
from urllib.error import HTTPError
from getpass import getpass

BASE = "http://localhost:8000/api"

RIDER_ID = input("Enter rider ID: ").strip()
ORDER_ID = input("Enter order ID: ").strip()

TOKEN = getpass("Paste rider JWT token: ").strip()


def request(path, method="GET", body=None):
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(body).encode() if body is not None else None,
        headers={
            "Authorization": f"Bearer {TOKEN}",
            "Content-Type": "application/json"
        },
        method=method
    )

    with urllib.request.urlopen(req, timeout=5) as response:
        return json.loads(response.read())


start = time.monotonic()
next_ping = 0

while time.monotonic() - start < 120:

    # Keep rider online with a location update every 5 seconds
    if time.monotonic() >= next_ping:
        request(
            f"/riders/{RIDER_ID}/location",
            "POST",
            {"lat": 28.6140, "lng": 77.2091}
        )
        next_ping = time.monotonic() + 5
        print("Rider online. Waiting for offer...")

    # Check for available offers every second
    result = request(f"/riders/{RIDER_ID}/offers")

    for offer in result["offers"]:

        if offer["order_id"] != ORDER_ID:
            continue

        print("Offer received:", offer["offer_id"])

        try:
            accepted = request(
                f"/riders/{RIDER_ID}/offers/{offer['offer_id']}/accept",
                "POST"
            )
            print("SUCCESS:", accepted)
            raise SystemExit(0)

        except HTTPError as error:
            if error.code != 409:
                raise
            print("Offer unavailable. Retrying...")

    time.sleep(1)

print("No matching offer accepted within 120 seconds.")