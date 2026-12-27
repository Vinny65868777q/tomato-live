from enum import Enum
from uuid import UUID, uuid4

from sqlalchemy import Enum as SQLEnum, Uuid
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy import ForeignKey, CheckConstraint

from decimal import Decimal
from datetime import datetime
from sqlalchemy import Numeric, DateTime, func

from sqlalchemy import String, UniqueConstraint

from sqlalchemy import Index, text

from datetime import datetime
from uuid import UUID as PythonUUID
from sqlalchemy import Uuid, DateTime, ForeignKey, func

class Base(DeclarativeBase):
    pass


class Role(str, Enum):
    CUSTOMER = "customer"
    RESTAURANT = "restaurant"
    RIDER = "rider"
    ADMIN = "admin"


class User(Base):
    __tablename__ = "users"

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4
    )

    role: Mapped[Role] = mapped_column(
        SQLEnum(Role, name="user_role"), nullable=False
    )

class Rider(Base):
    __tablename__ = "riders"

    id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id"), primary_key=True
    )

    capacity: Mapped[int] = mapped_column(
        default=2, nullable=False
    )

    active_orders: Mapped[int] = mapped_column(
        default=0, nullable=False
    )

    __table_args__ = (
        CheckConstraint("capacity > 0"),
        CheckConstraint("active_orders >= 0"),
        CheckConstraint("active_orders <= capacity"),
    )

class OrderStatus(str, Enum):
    PLACED = "PLACED"
    ACCEPTED = "ACCEPTED"
    READY = "READY"
    PICKED_UP = "PICKED_UP"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"

class Order(Base):
    __tablename__ = "orders"

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4
    )

    customer_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id"), nullable=False
    )

    restaurant_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id"), nullable=False
    )

    rider_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("riders.id"), nullable=True
    )

    status: Mapped[OrderStatus] = mapped_column(
        SQLEnum(OrderStatus, name="order_status"),
        default=OrderStatus.PLACED,
        nullable=False
    )

    total: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False
    )

    paid: Mapped[bool] = mapped_column(
        default=False, nullable=False
    )

    pickup_lat: Mapped[float]
    pickup_lng: Mapped[float]

    delivery_lat: Mapped[float]
    delivery_lng: Mapped[float]

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now()
    )

    idempotency_key: Mapped[str] = mapped_column(
        String(255), nullable=False
    )

    request_hash: Mapped[str] = mapped_column(
        String(64), nullable=False
    )

    __table_args__ = (
        CheckConstraint("total > 0"),
        UniqueConstraint(
            "customer_id",
            "idempotency_key",
            name="uq_customer_idempotency"
        ),
    )

class OfferStatus(str, Enum):
    PENDING = "PENDING"
    ACCEPTED = "ACCEPTED"
    EXPIRED = "EXPIRED"
    CANCELLED = "CANCELLED"


class DispatchOffer(Base):
    __tablename__ = "dispatch_offers"

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4
    )

    order_id: Mapped[UUID] = mapped_column(
        ForeignKey("orders.id"), nullable=False
    )

    rider_id: Mapped[UUID] = mapped_column(
        ForeignKey("riders.id"), nullable=False,
        index=True
    )

    status: Mapped[OfferStatus] = mapped_column(
        SQLEnum(OfferStatus, name="offer_status"),
        default=OfferStatus.PENDING,
        nullable=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now()
    )

    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )

    __table_args__ = (
        Index(
            "uq_active_offer_per_order",
            "order_id",
            unique=True,
            postgresql_where=text(
                "status IN ('PENDING', 'ACCEPTED')"
            )
        ),
    )

class PaymentEvent(Base):
    __tablename__ = "payment_events"

    event_id: Mapped[str] = mapped_column(
        String(255), primary_key=True
    )

    order_id: Mapped[UUID] = mapped_column(
        ForeignKey("orders.id"),
        nullable=False,
        index=True
    )

    event_type: Mapped[str] = mapped_column(
        String(100), nullable=False
    )

    amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False
    )

    processed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now()
    )

    __table_args__ = (
        CheckConstraint("amount > 0"),
    )

class OrderEvent(Base):
    __tablename__ = "order_events"

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4
    )

    order_id: Mapped[UUID] = mapped_column(
        ForeignKey("orders.id"), nullable=False
    )

    event_type: Mapped[str] = mapped_column(
        String(100), nullable=False
    )

    actor_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now()
    )

    __table_args__ = (
        Index(
            "ix_order_events_timeline",
            "order_id",
            "created_at"
        ),
    )

class DispatchJob(Base):

    __tablename__ = "dispatch_jobs"

    # One dispatch job per order
    order_id: Mapped[PythonUUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("orders.id"),
        primary_key=True
    )

    # When the worker should next attempt dispatch
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
        index=True
    )

    # When the dispatch job was created
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )