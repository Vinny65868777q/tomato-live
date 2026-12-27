import os
from uuid import UUID
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db, redis_client

from app.models import (
    Order,
    OrderStatus,
    Rider,
    DispatchJob,
    DispatchOffer,
    OfferStatus,
    OrderEvent
)

from pathlib import Path
from fastapi.responses import FileResponse

router = APIRouter(
    prefix="/api/ops",
    tags=["Operations"]
)

# Public aggregated metrics are enabled only for demo use
ENABLE_PUBLIC_OPS_DASHBOARD = (
    os.getenv(
        "ENABLE_PUBLIC_OPS_DASHBOARD", "false"
    ).lower() == "true"
)


@router.get("/metrics")
async def get_operations_metrics(
    db: AsyncSession = Depends(get_db)
):

    if not ENABLE_PUBLIC_OPS_DASHBOARD:
        raise HTTPException(404, "Dashboard disabled")

    # Count orders grouped by current status
    result = await db.execute(
        select(
            Order.status,
            func.count()
        ).group_by(Order.status)
    )

    status_counts = {
        status.value: 0
        for status in OrderStatus
    }

    for status, count in result.all():
        status_counts[status.value] = count

    # READY orders that still need a rider
    waiting_orders = await db.scalar(
        select(func.count())
        .select_from(Order)
        .where(
            Order.status == OrderStatus.READY,
            Order.rider_id.is_(None)
        )
    )

    # Count assigned orders awaiting pickup
    assigned_orders = await db.scalar(
        select(func.count())
        .select_from(Order)
        .where(
            Order.status == OrderStatus.READY,
            Order.rider_id.is_not(None)
        )
    )

    # Count jobs currently in dispatch queue
    queued_jobs = await db.scalar(
        select(func.count())
        .select_from(DispatchJob)
    )

    # Count active pending offers
    pending_offers = await db.scalar(
        select(func.count())
        .select_from(DispatchOffer)
        .where(
            DispatchOffer.status == OfferStatus.PENDING,
            DispatchOffer.expires_at > func.clock_timestamp()
        )
    )

    # Count all registered riders
    total_riders = await db.scalar(
        select(func.count()).select_from(Rider)
    )

    # Discover riders with active Redis heartbeats
    online_ids = set()

    async for key in redis_client.scan_iter(
        match="rider:*:last_seen"
    ):
        online_ids.add(
            UUID(key.split(":")[1])
        )

    available_slots = 0
    online_riders = 0

    if online_ids:

        riders = (
            await db.scalars(
                select(Rider).where(
                    Rider.id.in_(online_ids)
                )
            )
        ).all()

        online_riders = len(riders)

        # Pending offers reserve carrying capacity
        pending_rows = (
            await db.execute(
                select(
                    DispatchOffer.rider_id,
                    func.count()
                )
                .where(
                    DispatchOffer.rider_id.in_(online_ids),
                    DispatchOffer.status == OfferStatus.PENDING,
                    DispatchOffer.expires_at
                    > func.clock_timestamp()
                )
                .group_by(DispatchOffer.rider_id)
            )
        ).all()

        pending_counts = dict(pending_rows)

        available_slots = sum(
            max(
                0,
                rider.capacity
                - rider.active_orders
                - pending_counts.get(rider.id, 0)
            )
            for rider in riders
        )

    # Detect current capacity violations
    capacity_violations = await db.scalar(
        select(func.count())
        .select_from(Rider)
        .where(Rider.active_orders > Rider.capacity)
    )

    # Find orders with multiple assignment events
    duplicate_query = (
        select(OrderEvent.order_id)
        .where(
            OrderEvent.event_type == "RIDER_ASSIGNED"
        )
        .group_by(OrderEvent.order_id)
        .having(func.count() > 1)
        .subquery()
    )

    duplicate_assignments = await db.scalar(
        select(func.count())
        .select_from(duplicate_query)
    )

    # Return aggregate information, not customer or rider details
    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),

        "orders": {
            "total": sum(status_counts.values()),
            "by_status": status_counts,
            "awaiting_assignment": waiting_orders,
            "assigned_awaiting_pickup": assigned_orders
        },

        "dispatch": {
            "queued_jobs": queued_jobs,
            "pending_offers": pending_offers,
            "duplicate_assignment_orders":
                duplicate_assignments
        },

        "riders": {
            "registered": total_riders,
            "online": online_riders,
            "available_slots": available_slots,
            "capacity_violations": capacity_violations
        }
    }

    #An operations monitoring API that retrieves actual information from PostgreSQL and Redis:


@router.get("/dashboard", include_in_schema=False)
async def operations_dashboard():

    if not ENABLE_PUBLIC_OPS_DASHBOARD:
        raise HTTPException(404, "Dashboard disabled")

    return FileResponse(
        Path(__file__).parent / "static" / "ops.html",
        media_type="text/html"
    )