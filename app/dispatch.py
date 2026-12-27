from datetime import timedelta

from sqlalchemy import select, func

from app.database import SessionLocal, redis_client
from app.location import find_nearby_online_riders

from app.models import (
    Order,
    OrderStatus,
    Rider,
    DispatchJob,
    DispatchOffer,
    OfferStatus
)

from app.batch_guard import evaluate_batch

import logging

from app.surge import (
    ENABLE_SURGE_DISPATCH,
    NORMAL_RADIUS_KM,
    assess_surge
)

from app.surge_metrics import get_local_pressure

logger = logging.getLogger(__name__)

async def dispatch_candidates(db, order, job):

    # First search within the normal radius
    normal_riders = await find_nearby_online_riders(
        order.pickup_lat,
        order.pickup_lng,
        radius_km=NORMAL_RADIUS_KM
    )

    # Try nearby riders first
    for rider_id in normal_riders:
        yield rider_id, None

    # Expand search only when surge dispatch is enabled
    if not ENABLE_SURGE_DISPATCH:
        return

    # This point is reached only if normal candidates
    # did not produce a successful offer

    waiting_orders, available_slots = await get_local_pressure(
        db,
        order.pickup_lat,
        order.pickup_lng,
        normal_riders
    )

    # Calculate how long the dispatch job has been waiting
    now = await db.scalar(
        select(func.clock_timestamp())
    )

    wait_seconds = max(
        0,
        (now - job.created_at).total_seconds()
    )

    # Determine whether expanded search is justified
    decision = assess_surge(
        waiting_orders,
        available_slots,
        wait_seconds
    )

    if not decision.surge_active:
        return

    # Search within the expanded radius
    expanded_riders = await find_nearby_online_riders(
        order.pickup_lat,
        order.pickup_lng,
        radius_km=decision.search_radius_km
    )

    # Avoid trying riders already considered
    previously_checked = set(normal_riders)

    for rider_id in expanded_riders:

        if rider_id not in previously_checked:

            yield rider_id, decision


async def process_dispatch_job():

    async with SessionLocal() as db:
        async with db.begin():

            # Pick one dispatch job that is ready to process
            job = await db.scalar(
                select(DispatchJob)
                .where(
                    DispatchJob.next_attempt_at <= func.now()
                )
                .order_by(DispatchJob.next_attempt_at)
                .limit(1)
                .with_for_update(skip_locked=True)
            )

            if job is None:
                return False

            # Lock the order to prevent concurrent changes
            order = await db.scalar(
                select(Order)
                .where(Order.id == job.order_id)
                .with_for_update()
            )

            # Remove jobs that no longer require dispatch
            if (
                order is None
                or order.status != OrderStatus.READY
                or order.rider_id is not None
            ):
                await db.delete(job)
                return True

            now = await db.scalar(
                select(func.clock_timestamp())
            )

            # Check whether an offer already exists
            pending_offer = await db.scalar(
                select(DispatchOffer).where(
                    DispatchOffer.order_id == order.id,
                    DispatchOffer.status == OfferStatus.PENDING
                )
            )

            if pending_offer:

                # Wait if the offer is still valid
                if pending_offer.expires_at > now:
                    job.next_attempt_at = pending_offer.expires_at
                    return True

                # Otherwise, expire the offer
                pending_offer.status = OfferStatus.EXPIRED
                await db.flush()

            # Avoid immediately retrying riders whose offers expired
            recently_tried = set(
                (await db.scalars(
                    select(DispatchOffer.rider_id).where(
                        DispatchOffer.order_id == order.id,
                        DispatchOffer.status == OfferStatus.EXPIRED,
                        DispatchOffer.expires_at > now - timedelta(seconds=60)
                    )
                )).all()
            )

            async for rider_id, surge_decision in dispatch_candidates(db, order, job):

                if rider_id in recently_tried:
                    continue

                # Lock the rider and check carrying capacity
                rider = await db.scalar(
                    select(Rider)
                    .where(
                        Rider.id == rider_id,
                        Rider.active_orders < Rider.capacity
                    )
                    .with_for_update(skip_locked=True)
                )

                if rider is None:
                    continue

                # Recheck whether the rider is online
                if not await redis_client.exists(
                    f"rider:{rider_id}:last_seen"
                ):
                    continue

                # Count outstanding, unexpired offers
                pending_count = await db.scalar(
                    select(func.count())
                    .select_from(DispatchOffer)
                    .where(
                        DispatchOffer.rider_id == rider_id,
                        DispatchOffer.status == OfferStatus.PENDING,
                        DispatchOffer.expires_at > func.clock_timestamp()
                    )
                )

                if rider.active_orders + pending_count >= rider.capacity:
                    continue

                #Check whether the new order is route-compatible with the rider's existing orders. If it is not, skip this rider and try the next one.
                eligible, batch_plan = await evaluate_batch(
                    db,
                    rider.id,
                    order
                )

                #Try the next rider if batching is not feasible
                if not eligible:
                    continue

                # Create an offer valid for 30 seconds
                now = await db.scalar(
                    select(func.clock_timestamp())
                )
                expires_at = now + timedelta(seconds=30)

                db.add(
                    DispatchOffer(
                        order_id=order.id,
                        rider_id=rider.id,
                        status=OfferStatus.PENDING,
                        expires_at=expires_at
                    )
                )

                # Schedule the next check
                job.next_attempt_at = expires_at

                #Recored successful surge-based offer selections for future analysis. This data can help us understand how often surge dispatch is triggered and whether it effectively improves order assignment.
                if surge_decision is not None:
                    logger.info(
                        "Surge offer created: order=%s rider=%s reason=%s radius_km=%s demand_ratio=%s",
                        order.id,
                        rider.id,
                        surge_decision.reason,
                        surge_decision.search_radius_km,
                        surge_decision.demand_ratio
                    )

                return True

            # No eligible rider found: retry after 3 seconds
            job.next_attempt_at = (
                await db.scalar(select(func.clock_timestamp()))
                + timedelta(seconds=3)
            )

            return True