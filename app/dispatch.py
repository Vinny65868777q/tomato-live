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

            # Find nearby online riders
            rider_ids = await find_nearby_online_riders(
                order.pickup_lat,
                order.pickup_lng
            )

            for rider_id in rider_ids:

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

                return True

            # No eligible rider found: retry after 3 seconds
            job.next_attempt_at = (
                await db.scalar(select(func.clock_timestamp()))
                + timedelta(seconds=3)
            )

            return True