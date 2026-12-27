import hashlib
import json

from uuid import UUID
from decimal import Decimal

from fastapi import APIRouter
from pydantic import BaseModel, Field, ConfigDict

from app.models import OrderStatus
from app.models import Rider

from uuid import uuid4
from fastapi import Depends, Header, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import Order, OrderEvent, User, Role
from app.auth import require_roles
from app.models import DispatchJob

from app.auth import get_current_user


router = APIRouter(prefix="/api/orders", tags=["Orders"])


class OrderCreate(BaseModel):

    restaurant_id: UUID

    total: Decimal = Field(
        gt=0,
        max_digits=12,
        decimal_places=2
    )

    pickup_lat: float = Field(ge=-85.05112878, le=85.05112878)
    pickup_lng: float = Field(ge=-180, le=180)

    delivery_lat: float = Field(ge=-85.05112878, le=85.05112878)
    delivery_lng: float = Field(ge=-180, le=180)


class OrderResponse(BaseModel):

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    customer_id: UUID
    restaurant_id: UUID
    rider_id: UUID | None

    status: OrderStatus
    total: float
    paid: bool


@router.post("", response_model=OrderResponse, status_code=201)
async def create_order(
    request: OrderCreate,
    response: Response,
    idempotency_key: str = Header(
        ..., alias="Idempotency-Key",
        min_length=1, max_length=255
    ),
    user: User = Depends(require_roles(Role.CUSTOMER)),
    db: AsyncSession = Depends(get_db)
):

    if not idempotency_key.strip():
        raise HTTPException(400, "Invalid idempotency key")

    payload = request.model_dump(mode="json")
    payload["total"] = format(request.total, ".2f")

    request_hash = hashlib.sha256(
        json.dumps(payload, sort_keys=True).encode()
    ).hexdigest()

    async with db.begin():

        restaurant = await db.get(User, request.restaurant_id)

        if restaurant is None or restaurant.role != Role.RESTAURANT:
            raise HTTPException(404, "Restaurant not found")

        statement = (
            insert(Order)
            .values(
                id=uuid4(),
                customer_id=user.id,
                **request.model_dump(),
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                status=OrderStatus.PLACED,
                paid=False
            )
            .on_conflict_do_nothing(
                constraint="uq_customer_idempotency"
            )
            .returning(Order.id)
        )

        result = await db.execute(statement)
        order_id = result.scalar_one_or_none()

        if order_id is None:

            existing_order = await db.scalar(
                select(Order).where(
                    Order.customer_id == user.id,
                    Order.idempotency_key == idempotency_key
                )
            )

            if existing_order.request_hash != request_hash:
                raise HTTPException(
                    409,
                    "Idempotency key used for a different request"
                )

            response.status_code = 200
            return existing_order

        db.add(
            OrderEvent(
                order_id=order_id,
                event_type="ORDER_PLACED",
                actor_id=user.id
            )
        )

        order = await db.get(Order, order_id)

    return order

@router.get("/{order_id}", response_model=OrderResponse)
async def get_order(
    order_id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):

    order = await db.get(Order, order_id)

    if order is None:
        raise HTTPException(404, "Order not found")

    allowed = (
        user.role == Role.ADMIN
        or (user.role == Role.CUSTOMER
            and user.id == order.customer_id)
        or (user.role == Role.RESTAURANT
            and user.id == order.restaurant_id)
        or (user.role == Role.RIDER
            and user.id == order.rider_id)
    )

    if not allowed:
        raise HTTPException(403, "Access denied")

    return order

# Expected status update request
class OrderStatusUpdate(BaseModel):
    status: OrderStatus


# Define all legal state transitions
ALLOWED_TRANSITIONS = {
    OrderStatus.PLACED: {
        OrderStatus.ACCEPTED,
        OrderStatus.CANCELLED
    },

    OrderStatus.ACCEPTED: {
        OrderStatus.READY,
        OrderStatus.CANCELLED
    },
#This means an order that is READY can only move to PICKED_UP under our current policy.
    OrderStatus.READY: {
        OrderStatus.PICKED_UP
    },

    OrderStatus.PICKED_UP: {
        OrderStatus.DELIVERED
    },

    OrderStatus.DELIVERED: set(),

    OrderStatus.CANCELLED: set()
}

@router.post(
    "/{order_id}/status",
    response_model=OrderResponse
)
async def update_order_status(
    order_id: UUID,
    request: OrderStatusUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):

    async with db.begin():

        # Find and lock the order
        order = await db.scalar(
            select(Order)
            .where(Order.id == order_id)
            .with_for_update()
        )

        if order is None:
            raise HTTPException(404, "Order not found")

        new_status = request.status

        # Verify that the requested transition is legal
        if new_status not in ALLOWED_TRANSITIONS[order.status]:
            raise HTTPException(409, "Illegal status transition")

        # Check restaurant permissions
        if new_status in {
            OrderStatus.ACCEPTED,
            OrderStatus.READY
        }:

            if not (
                user.role == Role.ADMIN
                or (
                    user.role == Role.RESTAURANT
                    and user.id == order.restaurant_id
                )
            ):
                raise HTTPException(403, "Access denied")

        # Check rider permissions
        elif new_status in {
            OrderStatus.PICKED_UP,
            OrderStatus.DELIVERED
        }:

            if not (
                user.role == Role.ADMIN
                or (
                    user.role == Role.RIDER
                    and user.id == order.rider_id
                )
            ):
                raise HTTPException(403, "Access denied")

            if order.rider_id is None:
                raise HTTPException(409, "No rider assigned")

        # Check cancellation permissions
        elif new_status == OrderStatus.CANCELLED:

            if not (
                user.role == Role.ADMIN
                or (
                    user.role == Role.CUSTOMER
                    and user.id == order.customer_id
                )
                or (
                    user.role == Role.RESTAURANT
                    and user.id == order.restaurant_id
                )
            ):
                raise HTTPException(403, "Access denied")

        # Restaurant cannot accept an unpaid order
        if new_status == OrderStatus.ACCEPTED and not order.paid:
            raise HTTPException(409, "Payment required")

        # Synchronize pickup and delivery with rider asignment
        if new_status in {
            OrderStatus.PICKED_UP,
            OrderStatus.DELIVERED
        }:

            rider = await db.scalar(
                select(Rider)
                .where(Rider.id == order.rider_id)
                .with_for_update()
            )

            if rider is None or rider.active_orders <= 0:
                raise HTTPException(409, "Invalid rider assignment")

            if new_status == OrderStatus.DELIVERED:
                rider.active_orders -= 1

        # Update the order status
        order.status = new_status

        # Queue the order for asynchronous rider dispatch
        if new_status == OrderStatus.READY:
            db.add(
                DispatchJob(
                    order_id=order.id,
                )
            )
#Atomicity in Tomato Live
#Atomicity is one of the four ACID properties of database transactions. It means either all operations within a transaction succeed, or none of them are saved.

#In our project, when a restaurant marks an order as READY, we perform two database operations:
#1. Update the order status to READY.
#2. Insert the order into the dispatch queue.
#Both operations are performed inside the same database transaction (async with db.begin():). If inserting the dispatch job fails, PostgreSQL rolls back the order status update as well.

#Why is atomicity important here? Without it, an order could become READY but never enter the dispatch queue, meaning no rider would be assigned and the customer would keep waiting.

#Atomicity prevents such partially completed operations and maintains database consistency.


        # Record the status change in the order history
        db.add(
            OrderEvent(
                order_id=order.id,
                event_type=f"ORDER_{new_status.value}",
                actor_id=user.id
            )
        )

    return order