import asyncio
import random
from uuid import UUID

import httpx

from app.database import SessionLocal
from app.models import Rider

from scripts.test_helpers import (
    BASE_URL,
    auth,
    create_ready_order
)


async def get_offers(client, rider):

    response = await client.get(
        f"/api/riders/{rider['id']}/offers",
        headers=auth(rider["token"])
    )

    response.raise_for_status()
    return response.json()["offers"]


async def accept(client, rider, offer):

    return await client.post(
        f"/api/riders/{rider['id']}/offers/"
        f"{offer['offer_id']}/accept",
        headers=auth(rider["token"])
    )


async def complete_delivery(client, rider, order_id):

    for status in ("PICKED_UP", "DELIVERED"):

        response = await client.post(
            f"/api/orders/{order_id}/status",
            headers=auth(rider["token"]),
            json={"status": status}
        )

        response.raise_for_status()


async def check_capacity(rider_id, expected):

    async with SessionLocal() as db:

        rider = await db.get(Rider, UUID(rider_id))

        assert rider.active_orders == expected, (
            f"Expected {expected} active orders, "
            f"got {rider.active_orders}"
        )

        assert rider.active_orders <= rider.capacity


async def wait_for_offers(client, rider, expected):

    for _ in range(20):

        offers = await get_offers(client, rider)

        if len(offers) >= expected:
            return offers

        await asyncio.sleep(1)

    raise AssertionError("Timed out waiting for offers")


async def main():

    # Use a separate geographical area to minimise
    # interference from previous test actors
    lat = random.uniform(10, 13)
    lng = random.uniform(72, 75)

    async with httpx.AsyncClient(
        base_url=BASE_URL,
        timeout=15
    ) as client:

        # Create one rider with capacity of two orders
        response = await client.post(
            "/api/eval/actors",
            json={
                "riders": 1,
                "restaurants": 1,
                "customers": 1,
                "near": {"lat": lat, "lng": lng},
                "rider_capacity": 2
            }
        )

        response.raise_for_status()
        actors = response.json()

        rider = actors["riders"][0]
        customer = actors["customers"][0]
        restaurant = actors["restaurants"][0]

        # Create three READY orders concurrently
        orders = await asyncio.gather(
            *[
                create_ready_order(
                    client, customer, restaurant, lat, lng
                )
                for _ in range(3)
            ]
        )

        print("Created 3 competing orders")

        # Refresh rider location
        response = await client.post(
            f"/api/riders/{rider['id']}/location",
            headers=auth(rider["token"]),
            json={"lat": lat, "lng": lng}
        )

        response.raise_for_status()

        # Only two offers should be available
        offers = await wait_for_offers(client, rider, 2)

        assert len(offers) == 2
        assert len({o["order_id"] for o in offers}) == 2
        assert all(o["order_id"] in orders for o in offers)

        print("PASS: Only 2 offers generated")

        # Send two simultaneous acceptance requests
        # for each offer
        results = await asyncio.gather(
            *[
                accept(client, rider, offer)
                for offer in offers
                for _ in range(2)
            ]
        )

        codes = sorted(r.status_code for r in results)

        assert codes == [200, 200, 409, 409], codes

        print("PASS: Duplicate acceptance rejected")

        # Verify actual database capacity
        await check_capacity(rider["id"], 2)

        await asyncio.sleep(4)

        assert not await get_offers(client, rider)

        print("PASS: Rider capacity not exceeded")

        # Complete the first delivery
        await complete_delivery(
            client, rider, offers[0]["order_id"]
        )

        await check_capacity(rider["id"], 1)

        # Refresh rider location before next dispatch
        response = await client.post(
            f"/api/riders/{rider['id']}/location",
            headers=auth(rider["token"]),
            json={"lat": lat, "lng": lng}
        )

        response.raise_for_status()

        # The third order should now become available
        third_offer = (
            await wait_for_offers(client, rider, 1)
        )[0]

        remaining_order = set(orders) - {
            offer["order_id"] for offer in offers
        }

        assert third_offer["order_id"] in remaining_order

        response = await accept(client, rider, third_offer)
        response.raise_for_status()

        await check_capacity(rider["id"], 2)

        print("PASS: Released capacity reused")

        # Complete remaining deliveries
        await complete_delivery(
            client, rider, offers[1]["order_id"]
        )

        await complete_delivery(
            client, rider, third_offer["order_id"]
        )

        await check_capacity(rider["id"], 0)

        print("PASS: All deliveries completed")
        print("ALL CONCURRENCY TESTS PASSED")


if __name__ == "__main__":
    asyncio.run(main())