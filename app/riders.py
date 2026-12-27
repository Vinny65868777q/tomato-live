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

        # Assign order to rider
        order.rider_id = rider_id

        # Increase the rider's active order count
        rider.active_orders += 1

        # Mark the offer accepted
        offer.status = OfferStatus.ACCEPTED

        # Record the assignment in order history
        db.add(
            OrderEvent(
                order_id=order.id,
                event_type="RIDER_ASSIGNED",
                actor_id=rider_id
            )
        )

    return {
        "order_id": str(order_id),
        "rider_id": str(rider_id),
        "offer_status": "ACCEPTED"
    }