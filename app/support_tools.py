from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select

from app.database import SessionLocal, redis_client
from app.models import Order, OrderStatus, OrderEvent
from app.eta import distance_km, calculate_eta_seconds


async def get_order_facts(
    order_id: UUID,
    customer_id: UUID
):

    async with SessionLocal() as db:

        # Retrieve the actual order
        order = await db.get(Order, order_id)

        if order is None:
            raise HTTPException(404, "Order not found")

        # Protect customer privacy
        if order.customer_id != customer_id:
            raise HTTPException(403, "Access denied")

        # Retrieve recent order history
        result = await db.execute(
            select(
                OrderEvent.event_type,
                OrderEvent.created_at
            )
            .where(OrderEvent.order_id == order_id)
            .order_by(OrderEvent.created_at.desc())
            .limit(10)
        )

        timeline = [
            {
                "event": event,
                "time": timestamp.isoformat()
            }
            for event, timestamp in result.all()
        ]

        status = order.status
        paid = order.paid
        rider_id = order.rider_id

        pickup = (order.pickup_lat, order.pickup_lng)
        delivery = (order.delivery_lat, order.delivery_lng)

    rider_online = None
    eta_seconds = None

    # Get current rider information
    if rider_id and status in (
        OrderStatus.READY,
        OrderStatus.PICKED_UP
    ):

        rider_online = bool(
            await redis_client.exists(
                f"rider:{rider_id}:last_seen"
            )
        )

        positions = await redis_client.geopos(
            "riders:geo", str(rider_id)
        )

        if rider_online and positions and positions[0]:

            lng, lat = positions[0]

            if status == OrderStatus.READY:
                distance = (
                    distance_km(lat, lng, *pickup)
                    + distance_km(*pickup, *delivery)
                )
            else:
                distance = distance_km(
                    lat, lng, *delivery
                )

            eta_seconds = calculate_eta_seconds(distance)

    elif status == OrderStatus.DELIVERED:
        eta_seconds = 0

    # Return verified information to the AI
    return {
        "order_id": str(order_id),
        "status": status.value,
        "paid": paid,
        "rider_assigned": rider_id is not None,
        "rider_online": rider_online,
        "eta_seconds": eta_seconds,
        "recent_events": timeline
    }