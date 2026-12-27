import os
import hmac
import hashlib
import time
from uuid import UUID
from decimal import Decimal
from typing import Literal

from fastapi import Request, Header, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import Order, OrderEvent, PaymentEvent, OrderStatus

from fastapi import APIRouter, HTTPException


# Group all payment-related API endpoints
router = APIRouter(
    prefix="/api/payments",
    tags=["Payments"]
)

# Read the webhook secret from environment variables
WEBHOOK_SECRET = os.environ["PAYMENT_WEBHOOK_SECRET"]
SIGNATURE_TOLERANCE = 300 # Maximum allowed difference in seconds (5 minutes) between the webhook's timestamp and the server's current time to prevent replay attacks.

## Function to verify incoming payment webhook signatures
def verify_webhook_signature(
    raw_body: bytes,
    signature: str | None
):
## Reject requests that do not contain a signature
    if not signature:
        raise HTTPException(401, "Missing webhook signature")

    try:

        ## Extract the timestamp and signature
        # from the X-Signature header

        parts = dict(
            part.strip().split("=", 1)
            for part in signature.split(",")
        )
        
        #Extract the original timestamp as a string
        timestamp_text = parts["t"]

        # Convert timestamp into an integer for time comparison
        timestamp = int(timestamp_text)

        received_signature = bytes.fromhex(parts["v1"])

    except (ValueError, KeyError):
        raise HTTPException(401, "Invalid signature format")

    if abs(time.time() - timestamp) > SIGNATURE_TOLERANCE:
        raise HTTPException(401, "Expired webhook signature")

    signed_payload = timestamp_text.encode() + b"." + raw_body

    expected_signature = hmac.new(
        WEBHOOK_SECRET.encode(),
        signed_payload,
        hashlib.sha256
    ).digest()
    
    # Securely compare the received and expected signatures
    if not hmac.compare_digest(
        expected_signature,
        received_signature
    ):
        raise HTTPException(401, "Invalid webhook signature")

# Payment information supplied by the provider
class PaymentData(BaseModel):

    order_id: UUID

    amount: Decimal = Field(
        gt=0,
        max_digits=12,
        decimal_places=2
    )


# Complete payment webhook structure
class PaymentWebhook(BaseModel):

    id: str = Field(min_length=1, max_length=255)

    type: Literal["payment.succeeded"]

    data: PaymentData


@router.post("/webhook")
async def payment_webhook(
    event: PaymentWebhook,
    request: Request,
    x_signature: str | None = Header(
        default=None, alias="X-Signature"
    ),
    db: AsyncSession = Depends(get_db)
):

    # Read the original HTTP request body
    raw_body = await request.body()

    # Verify that the payment notification is authentic
    verify_webhook_signature(raw_body, x_signature)

    # Start a database transaction
    async with db.begin():

        # Find and lock the order against concurrent updates
        order = await db.scalar(
            select(Order)
            .where(Order.id == event.data.order_id)
            .with_for_update()
        )

        if order is None:
            raise HTTPException(404, "Order not found")

        # Verify that the payment matches the order amount
        if order.total != event.data.amount:
            raise HTTPException(400, "Payment amount mismatch")

        # Reject payment for a cancelled order
        if order.status == OrderStatus.CANCELLED:
            raise HTTPException(409, "Order is cancelled")

        # Prevent processing an already paid order
        if order.paid:
            raise HTTPException(409, "Order already paid")

        # Record the unique payment event
        statement = (
            insert(PaymentEvent)
            .values(
                event_id=event.id,
                order_id=order.id,
                event_type=event.type,
                amount=event.data.amount
            )
            .on_conflict_do_nothing(
                index_elements=[PaymentEvent.event_id]
            )
            .returning(PaymentEvent.event_id)
        )

        result = await db.execute(statement)

        # Reject duplicate payment event IDs
        if result.scalar_one_or_none() is None:
            raise HTTPException(409, "Duplicate payment event")

        # Mark the order as paid
        order.paid = True

        # Record the payment in the order's history
        db.add(
            OrderEvent(
                order_id=order.id,
                event_type="PAYMENT_SUCCEEDED"
            )
        )

    return {
        "status": "success",
        "order_id": str(order.id),
        "paid": True
    }