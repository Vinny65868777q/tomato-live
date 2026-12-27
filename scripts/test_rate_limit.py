import asyncio
import httpx

from scripts.test_helpers import BASE_URL, auth


async def main():

    async with httpx.AsyncClient(
        base_url=BASE_URL,
        timeout=20
    ) as client:

        location = {
            "lat": 28.6139,
            "lng": 77.2090
        }

        # Create two fresh riders
        response = await client.post(
            "/api/eval/actors",
            json={
                "riders": 2,
                "restaurants": 0,
                "customers": 0,
                "near": location,
                "rider_capacity": 2
            }
        )

        response.raise_for_status()

        rider_a, rider_b = response.json()["riders"]

        async def send_location(rider):

            return await client.post(
                f"/api/riders/{rider['id']}/location",
                headers=auth(rider["token"]),
                json=location
            )

        # Send 31 simultaneous updates from Rider A
        responses = await asyncio.gather(
            *[send_location(rider_a) for _ in range(31)]
        )

        allowed = [
            r for r in responses if r.status_code == 200
        ]

        blocked = [
            r for r in responses if r.status_code == 429
        ]

        print("Allowed requests:", len(allowed))
        print("Blocked requests:", len(blocked))

        assert len(allowed) == 30
        assert len(blocked) == 1

        print("Retry-After:", blocked[0].headers.get("Retry-After"))

        # Verify Rider B is not affected
        response = await send_location(rider_b)

        assert response.status_code == 200

        print("PASS: Independent user limits")
        print("ALL RATE LIMIT TESTS PASSED")


if __name__ == "__main__":
    asyncio.run(main())