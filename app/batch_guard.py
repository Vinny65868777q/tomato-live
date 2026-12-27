import os

from sqlalchemy import select, func

from app.batching import build_batch_plan

from app.models import (
    Order,
    OrderStatus,
    DispatchOffer,
    OfferStatus
)


# Feature flag allows us to enable batching safely
ENABLE_ROUTE_BATCHING = (
    os.getenv("ENABLE_ROUTE_BATCHING", "false").lower()
    == "true"
)


async def evaluate_batch(db, rider_id, candidate_order):

    # Preserve original dispatch behaviour when disabled
    if not ENABLE_ROUTE_BATCHING:
        return True, None

    # Retrieve orders already assigned to the rider
    active_orders = (
        await db.scalars(
            select(Order).where(
                Order.rider_id == rider_id,
                Order.id != candidate_order.id,
                Order.status.in_([
                    OrderStatus.READY,
                    OrderStatus.PICKED_UP
                ])
            )
        )
    ).all()

    # Retrieve outstanding, unexpired offers
    pending_orders = (
        await db.scalars(
            select(Order)
            .join(
                DispatchOffer,
                DispatchOffer.order_id == Order.id
            )
            .where(
                DispatchOffer.rider_id == rider_id,
                DispatchOffer.status == OfferStatus.PENDING,
                DispatchOffer.expires_at > func.clock_timestamp(),
                Order.id != candidate_order.id
            )
        )
    ).all()

    # Combine assigned orders and pending offers
    existing_orders = {
        order.id: order
        for order in [*active_orders, *pending_orders]
    }

    # No existing orders: normal assignment
    if not existing_orders:
        return True, None

    # Our optimized batching supports at most two orders
    if len(existing_orders) >= 2:
        return False, None

    existing_order = next(iter(existing_orders.values()))

    # Avoid adding another pickup after delivery has started
    if existing_order.status != OrderStatus.READY:
        return False, None

    # Use consistent ordering for route evaluation
    first, second = sorted(
        [existing_order, candidate_order],
        key=lambda order: (
            order.created_at,
            str(order.id)
        )
    )

    # Check geographical route compatibility
    plan = build_batch_plan(first, second)

    if plan is None:
        return False, None

    return True, plan