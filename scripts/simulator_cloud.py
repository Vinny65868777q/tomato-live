import asyncio
import argparse
import random
import time
import statistics
import math
import httpx

from scripts.test_helpers import (
    BASE_URL, auth, create_ready_order
)


async def main(args):

    if not BASE_URL.startswith("https://"):
        raise ValueError("Provide the cloud TEST_BASE_URL")

    print("Testing cloud backend:", BASE_URL)

    lat = random.uniform(15, 18)
    lng = random.uniform(73, 76)

    ready_times = {}
    assigned = {}
    assigned_riders = {}
    delivered = {}
    errors = []
    violations = []
    delivery_tasks = []
    stop = asyncio.Event()

    async with httpx.AsyncClient(
        base_url=BASE_URL,
        timeout=20,
        limits=httpx.Limits(max_connections=150)
    ) as client:

        baseline_response = await client.get("/api/ops/metrics")
        baseline_response.raise_for_status()
        baseline = baseline_response.json()

        # Create simulation actors
        response = await client.post(
            "/api/eval/actors",
            json={
                "riders": args.riders,
                "restaurants": 5,
                "customers": 20,
                "near": {"lat": lat, "lng": lng},
                "rider_capacity": 2
            }
        )

        response.raise_for_status()
        actors = response.json()

        riders = actors["riders"]
        restaurants = actors["restaurants"]
        customers = actors["customers"]

        print(f"Created {len(riders)} riders")

        # Simulate pickup and delivery
        async def deliver(rider, order_id):

            try:
                for status in ("PICKED_UP", "DELIVERED"):

                    if status == "DELIVERED":
                        await asyncio.sleep(
                            random.uniform(2, 5)
                        )

                    response = await client.post(
                        f"/api/orders/{order_id}/status",
                        headers=auth(rider["token"]),
                        json={"status": status}
                    )

                    response.raise_for_status()

                delivered[order_id] = time.monotonic()

            except Exception as error:
                errors.append(str(error))

        # Simulate an individual moving rider
        async def rider_loop(rider):

            next_ping = 0

            while not stop.is_set():

                try:
                    now = time.monotonic()

                    # GPS update every five seconds
                    if now >= next_ping:

                        response = await client.post(
                            f"/api/riders/{rider['id']}/location",
                            headers=auth(rider["token"]),
                            json={
                                "lat": lat + random.uniform(
                                    -0.01, 0.01
                                ),
                                "lng": lng + random.uniform(
                                    -0.01, 0.01
                                )
                            }
                        )

                        response.raise_for_status()
                        next_ping = now + 5

                    # Retrieve available offers
                    response = await client.get(
                        f"/api/riders/{rider['id']}/offers",
                        headers=auth(rider["token"])
                    )

                    response.raise_for_status()

                    for offer in response.json()["offers"]:

                        order_id = offer["order_id"]

                        if order_id not in ready_times:
                            continue

                        response = await client.post(
                            f"/api/riders/{rider['id']}/offers/"
                            f"{offer['offer_id']}/accept",
                            headers=auth(rider["token"])
                        )

                        if response.status_code == 409:
                            continue

                        response.raise_for_status()

                        # Detect duplicate successful assignments
                        if order_id in assigned:
                            violations.append(order_id)
                            continue

                        assigned[order_id] = (
                            time.monotonic()
                            - ready_times[order_id]
                        )

                        assigned_riders[order_id] = rider

                        task = asyncio.create_task(
                            deliver(rider, order_id)
                        )

                        delivery_tasks.append(task)

                except Exception as error:
                    errors.append(str(error))

                await asyncio.sleep(
                    random.uniform(1, 2)
                )

        # Create orders at controlled intervals
        async def submit_order(index):

            await asyncio.sleep(
                index * args.arrival_seconds / args.orders
            )

            try:
                order_id = await create_ready_order(
                    client,
                    random.choice(customers),
                    random.choice(restaurants),
                    lat,
                    lng
                )

                ready_times[order_id] = time.monotonic()

            except Exception as error:
                errors.append(str(error))

        start = time.monotonic()

        # Start all riders concurrently
        rider_tasks = [
            asyncio.create_task(rider_loop(rider))
            for rider in riders
        ]

        # Submit all orders
        await asyncio.gather(
            *[
                submit_order(i)
                for i in range(args.orders)
            ]
        )

        print(f"Submitted {len(ready_times)} READY orders")

        # Wait for deliveries until the deadline
        while (
            len(delivered) < args.orders
            and time.monotonic() - start < args.deadline_seconds
        ):
            await asyncio.sleep(0.5)

        stop.set()

        await asyncio.gather(*rider_tasks)
        await asyncio.gather(*delivery_tasks)

        elapsed = (
            max(delivered.values()) - start
            if delivered else time.monotonic() - start
        )

        # Verify cloud records through public APIs
        verification_limit = asyncio.Semaphore(15)

        async def verify_order(order_id, rider):

            async with verification_limit:

                try:
                    response = await client.get(
                        f"/api/orders/{order_id}",
                        headers=auth(rider["token"])
                    )

                    response.raise_for_status()
                    data = response.json()

                    assert data["status"] == "DELIVERED"
                    assert data["rider_id"] == rider["id"]

                    return True

                except Exception as error:
                    errors.append(
                        f"Order verification failed: {order_id}: {error}"
                    )
                    return False

        async def verify_rider(rider):

            async with verification_limit:

                try:
                    response = await client.get(
                        f"/api/riders/{rider['id']}/route",
                        headers=auth(rider["token"])
                    )

                    response.raise_for_status()
                    data = response.json()

                    assert data["active_orders"] <= rider["capacity"]
                    assert data["active_orders"] == 0

                    return True

                except Exception as error:
                    errors.append(
                        f"Rider verification failed: {rider['id']}: {error}"
                    )
                    return False

        verified_orders = sum(
            await asyncio.gather(*[
                verify_order(order_id, rider)
                for order_id, rider in assigned_riders.items()
            ])
        )

        verified_riders = sum(
            await asyncio.gather(*[
                verify_rider(rider)
                for rider in riders
            ])
        )

        final_response = await client.get("/api/ops/metrics")
        final_response.raise_for_status()
        final_metrics = final_response.json()

        duplicate_assignments = (
            final_metrics["dispatch"]["duplicate_assignment_orders"]
            - baseline["dispatch"]["duplicate_assignment_orders"]
        )

        capacity_violations = final_metrics["riders"]["capacity_violations"]

        print("Cloud orders independently verified:", verified_orders)
        print("Cloud riders independently verified:", verified_riders)

    print("\n===== SIMULATION RESULTS =====")
    print("Orders requested:", args.orders)
    print("Orders created:", len(ready_times))
    print("Orders assigned:", len(assigned))
    print("Orders delivered:", len(delivered))
    print("Duplicate assignments:", duplicate_assignments)
    print("Final capacity violations:", capacity_violations)
    print("Duplicate response violations:", len(violations))
    print("Errors:", len(errors))
    print("Delivery completion time:", round(elapsed, 2))

    if assigned:

        latencies = sorted(assigned.values())

        def percentile(p):
            index = math.ceil(p / 100 * len(latencies)) - 1
            return latencies[index]
        print(
            "Average dispatch latency:",
            round(statistics.mean(latencies), 2),
            "seconds"
        )
        print(
            "P50 dispatch latency:",
            round(percentile(50), 2),
            "seconds"
        )
        print(
            "P95 dispatch latency:",
            round(percentile(95), 2),
            "seconds"
        )
        print(
            "P99 dispatch latency:",
            round(percentile(99), 2),
            "seconds"
        )
        print(
            "Max dispatch latency:",
            round(max(latencies), 2),
            "seconds"
        )

    if errors:
        print("First errors:", errors[:5])

    assert len(delivered) == args.orders
    assert len(assigned) == args.orders
    assert verified_orders == args.orders
    assert verified_riders == args.riders
    assert duplicate_assignments == 0
    assert capacity_violations == 0
    assert not violations
    assert not errors
    assert elapsed <= args.deadline_seconds

    print("LOAD TEST PASSED")


if __name__ == "__main__":

    parser = argparse.ArgumentParser()

    parser.add_argument("--riders", type=int, default=100)
    parser.add_argument("--orders", type=int, default=300)
    parser.add_argument(
        "--arrival-seconds",
        type=float,
        default=90
    )
    parser.add_argument(
        "--deadline-seconds",
        type=float,
        default=120
    )
    asyncio.run(main(parser.parse_args()))