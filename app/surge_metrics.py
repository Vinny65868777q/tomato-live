import math

from sqlalchemy import select, func, or_

from app.models import (
    Order,
    OrderStatus,
    Rider,
    DispatchOffer,
    OfferStatus
)

from app.batching import distance_km
from app.surge import NORMAL_RADIUS_KM


async def get_local_pressure(
    db,
    pickup_lat,
    pickup_lng,
    nearby_rider_ids,
    radius_km=NORMAL_RADIUS_KM
):

    pickup_lat = float(pickup_lat)
    pickup_lng = float(pickup_lng)

    # Calculate a geographical bounding area
    lat_delta = radius_km / 110

    max_abs_lat = min(
        89.9,
        abs(pickup_lat) + lat_delta
    )

    lng_delta = min(
        180.0,
        radius_km / (
            110 * math.cos(math.radians(max_abs_lat))
        )
    )

    west = pickup_lng - lng_delta
    east = pickup_lng + lng_delta

    # Check whether an order already has a valid offer
    active_offer_exists = (
        select(DispatchOffer.id)
        .where(
            DispatchOffer.order_id == Order.id,
            DispatchOffer.status == OfferStatus.PENDING,
            DispatchOffer.expires_at > func.clock_timestamp()
        )
        .exists()
    )

    # Retrieve unassigned READY orders near the pickup
    query = select(
        Order.pickup_lat,
        Order.pickup_lng
    ).where(
        Order.status == OrderStatus.READY,
        Order.rider_id.is_(None),
        ~active_offer_exists,
        Order.pickup_lat.between(
            pickup_lat - lat_delta,
            pickup_lat + lat_delta
        )
    )

    # Handle longitude boundaries
    if lng_delta < 180:

        if west < -180:
            query = query.where(
                or_(
                    Order.pickup_lng >= west + 360,
                    Order.pickup_lng <= east
                )
            )

        elif east > 180:
            query = query.where(
                or_(
                    Order.pickup_lng >= west,
                    Order.pickup_lng <= east - 360
                )
            )

        else:
            query = query.where(
                Order.pickup_lng.between(west, east)
            )

    waiting_locations = (
        await db.execute(query)
    ).all()

    # Use actual geographical distance to filter the area
    waiting_orders = sum(
        1
        for lat, lng in waiting_locations
        if distance_km(
            pickup_lat,
            pickup_lng,
            lat,
            lng
        ) <= radius_km
    )

    # No online nearby riders means zero available capacity
    if not nearby_rider_ids:
        return waiting_orders, 0

    # Retrieve capacities of nearby online riders
    riders = (
        await db.scalars(
            select(Rider).where(
                Rider.id.in_(nearby_rider_ids)
            )
        )
    ).all()

    # Count unexpired pending offers for each rider
    pending_rows = (
        await db.execute(
            select(
                DispatchOffer.rider_id,
                func.count()
            )
            .where(
                DispatchOffer.rider_id.in_(
                    nearby_rider_ids
                ),
                DispatchOffer.status == OfferStatus.PENDING,
                DispatchOffer.expires_at > func.clock_timestamp()
            )
            .group_by(DispatchOffer.rider_id)
        )
    ).all()

    pending_counts = {
        rider_id: count
        for rider_id, count in pending_rows
    }

    # Calculate actual remaining carrying slots
    available_slots = sum(
        max(
            0,
            rider.capacity
            - rider.active_orders
            - pending_counts.get(rider.id, 0)
        )
        for rider in riders
    )

    return waiting_orders, available_slots