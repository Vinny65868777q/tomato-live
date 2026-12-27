import asyncio
import json
import time
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse

from app.auth import get_current_user
from app.database import SessionLocal, redis_client
from app.models import Order, OrderStatus, User, Role
from app.eta import distance_km, calculate_eta_seconds


router = APIRouter(
    prefix="/api/orders",
    tags=["Live Tracking"]
)


@router.get("/{order_id}/track")
async def track_order(
    order_id: UUID,
    request: Request,
    user: User = Depends(get_current_user)
):

    # Verify ownership before opening the connection
    async with SessionLocal() as db:
        order = await db.get(Order, order_id)

        if order is None:
            raise HTTPException(404, "Order not found")

        if user.role != Role.ADMIN and (
            user.role != Role.CUSTOMER
            or order.customer_id != user.id
        ):
            raise HTTPException(403, "Access denied")

    # Continuously generate tracking updates
    async def event_stream():

        previous = None
        last_sent = time.monotonic()

        while not await request.is_disconnected():

            # Use a fresh session for every update
            async with SessionLocal() as db:
                order = await db.get(Order, order_id)

                if order is None:
                    return

                status = order.status
                rider_id = order.rider_id
                pickup = (order.pickup_lat, order.pickup_lng)
                delivery = (order.delivery_lat, order.delivery_lng)

            location = None
            online = False
            eta = None

            terminal = status in (
                OrderStatus.DELIVERED,
                OrderStatus.CANCELLED
            )

            if status == OrderStatus.DELIVERED:
                eta = 0

            # Get rider location from Redis
            if rider_id and not terminal:

                positions = await redis_client.geopos(
                    "riders:geo", str(rider_id)
                )

                online = bool(
                    await redis_client.exists(
                        f"rider:{rider_id}:last_seen"
                    )
                )

                if positions and positions[0]:

                    lng, lat = positions[0]

                    location = {
                        "lat": lat,
                        "lng": lng
                    }

                    if online:

                        # Before pickup, include both journey legs
                        if status == OrderStatus.READY:
                            distance = (
                                distance_km(lat, lng, *pickup)
                                + distance_km(*pickup, *delivery)
                            )
                        else:
                            distance = distance_km(
                                lat, lng, *delivery
                            )

                        eta = calculate_eta_seconds(distance)

            # Prepare customer tracking information
            data = {
                "order_id": str(order_id),
                "status": status.value,
                "rider_id": str(rider_id) if rider_id else None,
                "location": location,
                "rider_online": online,
                "eta_seconds": eta,
                "eta_minutes": (
                    round(eta / 60, 1)
                    if eta is not None else None
                )
            }

            # Send an update only when information changes
            if data != previous:
                yield f"data: {json.dumps(data)}\n\n"
                previous = data
                last_sent = time.monotonic()

            # Keep the connection alive
            elif time.monotonic() - last_sent >= 15:
                yield ": heartbeat\n\n"
                last_sent = time.monotonic()

            # Stop tracking completed or cancelled orders
            if terminal:
                return

            await asyncio.sleep(2)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no"
        }
    )