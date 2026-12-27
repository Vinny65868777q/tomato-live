import os
import uuid
import asyncio
import httpx

BASE_URL = os.getenv("BASE_URL", "http://api:8000")


def auth(actor):
    return {"Authorization": f"Bearer {actor['token']}"}


async def main():

    async with httpx.AsyncClient(
        base_url=BASE_URL,
        timeout=20
    ) as client:

        # Create independent test actors
        response = await client.post(
            "/api/eval/actors",
            json={
                "riders": 1,
                "restaurants": 2,
                "customers": 2,
                "near": {
                    "lat": 28.6139,
                    "lng": 77.2090
                },
                "rider_capacity": 2
            }
        )
        response.raise_for_status()

        actors = response.json()

        customer_a, customer_b = actors["customers"]
        restaurant_a, restaurant_b = actors["restaurants"]

        key = str(uuid.uuid4())

        payload = {
            "restaurant_id": restaurant_a["id"],
            "total": 500,
            "pickup_lat": 28.6139,
            "pickup_lng": 77.2090,
            "delivery_lat": 28.6300,
            "delivery_lng": 77.2200
        }

        headers = {
            **auth(customer_a),
            "Idempotency-Key": key
        }

        # TEST 1: Submit ten identical requests concurrently
        responses = await asyncio.gather(*[
            client.post(
                "/api/orders",
                headers=headers,
                json=payload
            )
            for _ in range(10)
        ])

        codes = [r.status_code for r in responses]

        assert codes.count(201) == 1, codes
        assert codes.count(200) == 9, codes

        order_ids = {
            r.json()["id"]
            for r in responses
        }

        assert len(order_ids) == 1

        order_id = next(iter(order_ids))

        print("PASS: 10 concurrent requests created one order")

        # TEST 2: Required response fields
        data = responses[0].json()

        assert {"id", "status", "total"} <= data.keys()
        assert data["status"] == "PLACED"
        assert data["total"] == 500
        assert data["paid"] is False

        print("PASS: Required order contract verified")

        # TEST 3: Same key but different order payload
        response = await client.post(
            "/api/orders",
            headers=headers,
            json={**payload, "total": 600}
        )

        assert response.status_code == 409

        print("PASS: Conflicting idempotency key rejected")

        # TEST 4: Idempotency keys are scoped by customer
        response = await client.post(
            "/api/orders",
            headers={
                **auth(customer_b),
                "Idempotency-Key": key
            },
            json=payload
        )

        assert response.status_code == 201

        second_order_id = response.json()["id"]
        assert second_order_id != order_id

        print("PASS: Independent customer idempotency")

        # TEST 5: Another customer cannot read this order
        response = await client.get(
            f"/api/orders/{order_id}",
            headers=auth(customer_b)
        )

        assert response.status_code == 403

        print("PASS: Cross-customer access rejected")

        # TEST 6: Another restaurant cannot accept it
        response = await client.post(
            f"/api/orders/{order_id}/status",
            headers=auth(restaurant_b),
            json={"status": "ACCEPTED"}
        )

        assert response.status_code == 403

        print("PASS: Unauthorized restaurant rejected")

        # TEST 7: Restaurant cannot accept unpaid order
        response = await client.post(
            f"/api/orders/{order_id}/status",
            headers=auth(restaurant_a),
            json={"status": "ACCEPTED"}
        )

        assert response.status_code == 409

        print("PASS: Unpaid order acceptance rejected")

        # TEST 8: Illegal status transition
        response = await client.post(
            f"/api/orders/{order_id}/status",
            headers=auth(restaurant_a),
            json={"status": "READY"}
        )

        assert response.status_code == 409

        print("PASS: Illegal status transition rejected")

        # TEST 9: Verify missing authentication is rejected
        response = await client.get(
            f"/api/orders/{order_id}"
        )

        assert response.status_code in [401, 403]

        print("PASS: Unauthenticated request rejected")

        # Cancel the unpaid test orders to avoid leftovers
        for actor, test_order_id in [
            (customer_a, order_id),
            (customer_b, second_order_id)
        ]:

            response = await client.post(
                f"/api/orders/{test_order_id}/status",
                headers=auth(actor),
                json={"status": "CANCELLED"}
            )

            response.raise_for_status()

            assert response.json()["status"] == "CANCELLED"

        print("PASS: Cancellation rules verified")

        print("\nALL ORDER CONTRACT TESTS PASSED")


asyncio.run(main())