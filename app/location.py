from uuid import UUID
from app.database import redis_client


async def find_nearby_online_riders(
    lat: float,
    lng: float,
    radius_km: float = 5
):

    # Find nearby riders, sorted nearest to farthest
    rider_ids = await redis_client.geosearch(
        "riders:geo",
        longitude=lng,
        latitude=lat,
        radius=radius_km,
        unit="km",
        sort="ASC"
    )

    if not rider_ids:
        return []

    # Check whether each nearby rider is online
    async with redis_client.pipeline() as pipe:

        for rider_id in rider_ids:
            pipe.exists(f"rider:{rider_id}:last_seen")

        online_results = await pipe.execute()

    # Return only online riders
    return [
        UUID(rider_id)
        for rider_id, online in zip(
            rider_ids, online_results
        )
        if online
    ]