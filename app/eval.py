import os
import time

from uuid import uuid4
from fastapi import Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db, redis_client
from app.models import User, Rider, Role
from app.auth import create_access_token


from pydantic import BaseModel, Field
from fastapi import APIRouter

router = APIRouter(prefix="/api/eval", tags=["Evaluation"])


class Coordinates(BaseModel):
    lat: float = Field(ge=-85.05112878, le=85.05112878)
    lng: float = Field(ge=-180, le=180)


class EvalActorsRequest(BaseModel):
    riders: int = Field(ge=0, le=1000)
    restaurants: int = Field(ge=0, le=1000)
    customers: int = Field(ge=0, le=1000)

    near: Coordinates

    rider_capacity: int = Field(default=2, ge=1, le=100)

@router.post("/actors")
async def create_actors(
    request: EvalActorsRequest,
    db: AsyncSession = Depends(get_db)
):

    if os.getenv("ENABLE_EVAL_ACTORS", "false").lower() != "true":
        raise HTTPException(
            status_code=404,
            detail="Not found"
        )

    customers = [
        User(id=uuid4(), role=Role.CUSTOMER)
        for _ in range(request.customers)
    ]

    restaurants = [
        User(id=uuid4(), role=Role.RESTAURANT)
        for _ in range(request.restaurants)
    ]

    riders = [
        User(id=uuid4(), role=Role.RIDER)
        for _ in range(request.riders)
    ]

    async with db.begin():

        db.add_all(customers + restaurants + riders)

        await db.flush()

        db.add_all([
            Rider(
                id=rider.id,
                capacity=request.rider_capacity,
                active_orders=0
            )
            for rider in riders
        ])

    async with redis_client.pipeline(transaction=True) as pipe:

        for rider in riders:
            pipe.geoadd(
                "riders:geo",
                (
                    request.near.lng,
                    request.near.lat,
                    str(rider.id)
                )
            )

            pipe.set(
                f"rider:{rider.id}:last_seen",
                int(time.time()),
                ex=60
            )

        await pipe.execute()

    def actor_response(user):
        return {
            "id": str(user.id),
            "token": create_access_token(user.id, user.role)
        }

    return {
        "customers": [
            actor_response(user) for user in customers
        ],
        "restaurants": [
            actor_response(user) for user in restaurants
        ],
        "riders": [
            {
                **actor_response(user),
                "capacity": request.rider_capacity
            }
            for user in riders
        ]
    }