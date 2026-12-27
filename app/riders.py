import time
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.auth import require_roles
from app.database import redis_client
from app.models import User, Role

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.models import DispatchOffer, OfferStatus
from app.models import Order, OrderStatus, Rider, OrderEvent
from app.rate_limit import enforce_rate_limit
from app.batch_guard import evaluate_batch
from app.models import DispatchJob
from sqlalchemy import update

from app.batching import build_batch_plan
from app.batch_guard import ENABLE_ROUTE_BATCHING

router = APIRouter(
    prefix="/api/riders",
    tags=["Riders"]
)


# Validate the GPS coordinates received from the rider
class RiderLocation(BaseModel):
    lat: float = Field(ge=-85.05112878, le=85.05112878)
    lng: float = Field(ge=-180, le=180)


@router.post("/{rider_id}/location")
async def update_location(
    rider_id: UUID,
    location: RiderLocation,
    user: User = Depends(require_roles(Role.RIDER))
):

    # A rider can only update their own location
    if user.id != rider_id:
        raise HTTPException(
            status_code=403,
            detail="Access denied"
        )

    await enforce_rate_limit(
        "location",
        user.id,
        limit=30,
        window_seconds=60
    )

    # Record the current time
    timestamp = int(time.time())

    # Group Redis operations together
    async with redis_client.pipeline() as pipe:

        # Store the latest geographical location
        pipe.geoadd(
            "riders:geo",
            (location.lng, location.lat, str(rider_id))
        )

        # Record when the rider was last active
        pipe.set(
            f"rider:{rider_id}:last_seen",
            timestamp,
            ex=60
        )

        await pipe.execute()

    return {
        "rider_id": str(rider_id),
        "lat": location.lat,
        "lng": location.lng,
        "online": True
    }


@router.get("/{rider_id}/offers")
async def get_offers(
    rider_id: UUID,
    user: User = Depends(require_roles(Role.RIDER)),
    db: AsyncSession = Depends(get_db)
):

    # Prevent riders from viewing another rider's offers
    if user.id != rider_id:
        raise HTTPException(
            status_code=403,
            detail="Access denied"
        )

    # Retrieve only pending and unexpired offers
    result = await db.scalars(
        select(DispatchOffer).where(
            DispatchOffer.rider_id == rider_id,
            DispatchOffer.status == OfferStatus.PENDING,
            DispatchOffer.expires_at > func.clock_timestamp()
        )
    )

    offers = result.all()

    return {
        "offers": [
            {
                "offer_id": str(offer.id),
                "order_id": str(offer.order_id)
            }
            for offer in offers
        ]
    }

@router.post("/{rider_id}/offers/{offer_id}/accept")
async def accept_offer(
    rider_id: UUID,
    offer_id: UUID,
    user: User = Depends(require_roles(Role.RIDER)),
    db: AsyncSession = Depends(get_db)
):

    # A rider can only accept their own offers
    if user.id != rider_id:
        raise HTTPException(403, "Access denied")

    route_rejected = False

    async with db.begin():

        # Find the order linked to this offer
        order_id = await db.scalar(
            select(DispatchOffer.order_id).where(
                DispatchOffer.id == offer_id,
                DispatchOffer.rider_id == rider_id
            )
        )

        if order_id is None:
            raise HTTPException(404, "Offer not found")

        # Lock the order to prevent double assignment
        order = await db.scalar(
            select(Order)
            .where(Order.id == order_id)
            .with_for_update()
        )

        # Verify that the order can still be assigned
        if (
            order is None
            or order.status != OrderStatus.READY
            or order.rider_id is not None
        ):
            raise HTTPException(
                409, "Order is no longer available"
            )

        # Retrieve and lock the offer
        offer = await db.scalar(
            select(DispatchOffer)
            .where(DispatchOffer.id == offer_id)
            .with_for_update()
        )

        if offer.status != OfferStatus.PENDING:
            raise HTTPException(
                409, "Offer is no longer pending"
            )

        # Lock rider to prevent exceeding capacity
        rider = await db.scalar(
            select(Rider)
            .where(Rider.id == rider_id)
            .with_for_update()
        )

        if rider is None:
            raise HTTPException(404, "Rider not found")

        # Check available capacity
        if rider.active_orders >= rider.capacity:
            raise HTTPException(
                409, "Rider capacity exceeded"
            )

        # Check expiry after acquiring the locks
        now = await db.scalar(
            select(func.clock_timestamp())
        )

        if offer.expires_at <= now:
            raise HTTPException(409, "Offer expired")


        # Recheck batch compatibility while rider is locked
        eligible, batch_plan = await evaluate_batch(
            db,
            rider.id,
            order
        )

        # Recheck expiry after route evaluation
        now = await db.scalar(
            select(func.clock_timestamp())
        )

        if offer.expires_at <= now:
            raise HTTPException(409, "Offer expired")

        if not eligible:

            # End an offer that is no longer suitable
            offer.status = OfferStatus.EXPIRED
            offer.expires_at = now
            route_rejected = True

        else:

            # Assign order to rider
            order.rider_id = rider_id

            # Increase the rider's active order count
            rider.active_orders += 1

            # Mark the offer as accepted
            offer.status = OfferStatus.ACCEPTED

            # Record the assignment in order history
            db.add(
                OrderEvent(
                    order_id=order.id,
                    event_type="RIDER_ASSIGNED",
                    actor_id=rider_id
                )
            )

    # First transaction has completed and locks are released
    if route_rejected:

        # Reschedule the dispatch job for immediate retry
        async with db.begin():

            await db.execute(
                update(DispatchJob)
                .where(DispatchJob.order_id == order_id)
                .values(
                    next_attempt_at=func.clock_timestamp()
                )
            )

        raise HTTPException(
            409,
            "Offer rejected due to route incompatibility"
        )

    return {
        "order_id": str(order_id),
        "rider_id": str(rider_id),
        "offer_status": "ACCEPTED"
    }

@router.get("/{rider_id}/route")
async def get_rider_route(
    rider_id: UUID,
    user: User = Depends(require_roles(Role.RIDER)),
    db: AsyncSession = Depends(get_db)
):

    # Riders can only access their own delivery route
    if user.id != rider_id:
        raise HTTPException(403, "Access denied")

    # Retrieve currently assigned, unfinished orders
    orders = (
        await db.scalars(
            select(Order)
            .where(
                Order.rider_id == rider_id,
                Order.status.in_([
                    OrderStatus.READY,
                    OrderStatus.PICKED_UP
                ])
            )
            .order_by(Order.created_at, Order.id)
        )
    ).all()

    plan = None

    # Optimize delivery sequence when there are two orders
    if ENABLE_ROUTE_BATCHING and len(orders) == 2:
        plan = build_batch_plan(
            orders[0],
            orders[1]
        )

    order_map = {
        str(order.id): order
        for order in orders
    }

    stops = []

    # Add a stop to the recommended route
    def add_stop(order, stop_type):

        if stop_type == "PICKUP":
            lat = order.pickup_lat
            lng = order.pickup_lng
        else:
            lat = order.delivery_lat
            lng = order.delivery_lng

        stops.append({
            "type": stop_type,
            "order_id": str(order.id),
            "lat": float(lat),
            "lng": float(lng)
        })

    if plan:

        # Collect all orders that are not picked up yet
        for order in orders:

            if order.status == OrderStatus.READY:
                add_stop(order, "PICKUP")

        # Deliver in the optimized sequence
        for order_id in plan.delivery_sequence:
            add_stop(
                order_map[order_id],
                "DELIVERY"
            )

        delivery_sequence = list(plan.delivery_sequence)

        estimated_savings = {
            "separate_distance_km": round(
                plan.separate_distance_km, 2
            ),
            "batched_distance_km": round(
                plan.batched_distance_km, 2
            ),
            "distance_saved_km": round(
                plan.distance_saved_km, 2
            ),
            "saving_percent": round(
                plan.distance_saved_km
                / plan.separate_distance_km * 100,
                2
            )
        }

    else:

        # Normal route for single or unoptimized orders
        delivery_sequence = []

        for order in orders:

            if order.status == OrderStatus.READY:
                add_stop(order, "PICKUP")

            add_stop(order, "DELIVERY")

            delivery_sequence.append(str(order.id))

        estimated_savings = None

    return {
        "rider_id": str(rider_id),
        "active_orders": len(orders),
        "optimized": plan is not None,
        "delivery_sequence": delivery_sequence,
        "stops": stops,
        "estimated_batch_savings": estimated_savings
    }